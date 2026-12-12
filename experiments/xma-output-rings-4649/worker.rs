use super::*;
use std::arch::asm;
use std::io::Write;
use std::sync::mpsc;
use std::time::Duration;

const CONTROL: u32 = 3 << 13;
const FRAMES: usize = 2;
const CHANNELS: usize = 2;
const RING_BLOCKS: usize = 31;
const FRAME_LANES: usize = CHANNELS * xma::FRAME_SAMPLES;

struct Frame {
    address: u32,
    number: u32,
    bad_count: u32,
    control: u32,
    thread: std::thread::ThreadId,
    samples: Vec<u32>,
    pcm: Vec<i16>,
}

static CAPTURE: OnceLock<mpsc::Sender<Frame>> = OnceLock::new();

fn mxcsr() -> u32 {
    let mut csr = 0_u32;
    // SAFETY: the instruction stores four bytes into the live u32.
    unsafe {
        asm!("stmxcsr [{addr}]", addr = in(reg) &mut csr, options(nostack, preserves_flags));
    }
    csr
}

fn set_mxcsr(csr: u32) {
    // SAFETY: the caller uses a previously read value with only RC changed.
    unsafe {
        asm!("ldmxcsr [{addr}]", addr = in(reg) &csr, options(nostack, preserves_flags));
    }
}

struct RestoreMode(u32);
impl Drop for RestoreMode {
    fn drop(&mut self) {
        set_mxcsr(self.0);
    }
}

fn caller_mode(mode: u32) -> RestoreMode {
    assert!(mode < 4);
    let original = mxcsr();
    set_mxcsr((original & !CONTROL) | (mode << 13));
    assert_eq!(mxcsr() & CONTROL, mode << 13);
    RestoreMode(original)
}

pub(super) fn frame(voice: &Voice, address: u32) {
    if let Some(tx) = CAPTURE.get() {
        assert_eq!(std::thread::current().name(), Some("larp XMA decoder"));
        tx.send(Frame {
            address,
            number: voice.trace.frames,
            bad_count: voice.trace.bad_frames,
            control: (mxcsr() & CONTROL) >> 13,
            thread: std::thread::current().id(),
            samples: xma::take_overlap_pcm_probe(),
            pcm: voice.scratch.clone(),
        }).unwrap();
    }
}

struct ApuBuffer {
    pointer: *mut c_void,
    address: u32,
}

impl ApuBuffer {
    fn allocate(size: u32) -> Self {
        let (mut pointer, mut address) = (std::ptr::null_mut(), 0);
        assert_eq!(ApuAlloc(&mut pointer, &mut address, size, 0x800, 1), S_OK);
        Self { pointer, address }
    }
}

impl Drop for ApuBuffer {
    fn drop(&mut self) {
        ApuFree(self.pointer);
    }
}

struct Contexts;
impl Drop for Contexts {
    fn drop(&mut self) {
        assert_eq!(AcpHalReleaseShapeContexts(), S_OK);
    }
}

fn packet() -> Vec<u8> {
    let source = include_bytes!("worker-synthetic.bin");
    let bits = ((source[0] as usize) << 7) | ((source[1] as usize) >> 1);
    assert_eq!(source.len(), bits.div_ceil(8));
    assert!(bits * FRAMES + 32 <= xma::PACKET_BYTES * 8);
    let mut packet = vec![0xFF; xma::PACKET_BYTES];
    packet[..4].copy_from_slice(&((FRAMES as u32) << 26).to_be_bytes());
    for frame in 0..FRAMES {
        for bit in 0..bits {
            let destination = 32 + frame * bits + bit;
            let mask = 0x80 >> (destination % 8);
            let set = if bit == bits - 1 {
                frame + 1 < FRAMES
            } else {
                (source[bit / 8] & (0x80 >> (bit % 8))) != 0
            };
            if set {
                packet[destination / 8] |= mask;
            } else {
                packet[destination / 8] &= !mask;
            }
        }
    }
    packet
}

#[test]
#[ignore = "one dedicated process per rounding mode"]
fn decode_thread_inherits_first_submitter_mode() {
    assert!(std::arch::is_x86_feature_detected!("avx2"));
    let mode: u32 = std::env::var("XMA_PROBE_MODE").unwrap().parse().unwrap();
    let pathname = std::env::var_os("XMA_PROBE_VALUES").unwrap();
    let mut csv = std::io::BufWriter::new(std::fs::File::create(pathname).unwrap());
    writeln!(csv, "voice\tframe\tlane\tcaller_rc\tworker_rc\tfloat_bits\tpcm").unwrap();
    let (tx, rx) = mpsc::channel();
    assert!(CAPTURE.set(tx).is_ok());
    let inputs = std::array::from_fn::<_, 2, _>(|_| ApuBuffer::allocate(xma::PACKET_BYTES as u32));
    let outputs = std::array::from_fn::<_, 2, _>(|_| ApuBuffer::allocate((RING_BLOCKS * BLOCK_BYTES) as u32));
    let bits = packet();
    let mut request = ShapeContexts {
        counts: [0, 0, 0, 0, 2, 0],
        arrays: [std::ptr::null_mut(); 6],
        apu: [0; 6],
    };
    assert_eq!(AcpHalAllocateShapeContexts(&mut request), S_OK);
    let _contexts = Contexts;
    for slot in 0..2u32 {
        // Each inactive context is written before enabling it.
        let state = xma();
        let context = state.context(slot).unwrap();
        let _ring = lock(&state.slots[slot as usize].ring);
        let source = &inputs[slot as usize];
        // SAFETY: the allocated destination is exactly one packet and separate from bytes.
        unsafe { std::ptr::copy_nonoverlapping(bits.as_ptr(), source.pointer.cast(), bits.len()) };
        context.set(0, 1 | (1 << 20) | ((RING_BLOCKS as u32) << 22));
        context.set(1, (1 << 31) | (1 << 29) | (3 << 27));
        context.set(5, source.address);
        context.set(7, outputs[slot as usize].address);
    }

    let original = mxcsr() & CONTROL;
    // The Windows startup path can reset RC. Record observed state when
    // trying another platform while still requiring it to stay on one worker.
    let record_only = std::env::var("XMA_PROBE_EXPECTED_MODE").as_deref() == Ok("record");
    let mut worker_mode = (!record_only).then_some(mode);
    let parent = std::thread::current().id();
    let mut worker = None;
    let mut expected_pcm: [Vec<i16>; 2] = std::array::from_fn(|_| Vec::new());
    for slot in 0..2u32 {
        let submit_mode = if slot == 0 { mode } else { (mode + 1) % 4 };
        {
            let _restore = caller_mode(submit_mode);
            assert!(xma_command(ENABLE_XMA, |idx| (idx == 0).then_some(slot)));
        }
        assert_eq!(mxcsr() & CONTROL, original);
        for number in 1..=FRAMES {
            let capture = rx.recv_timeout(Duration::from_secs(8)).unwrap();
            assert_eq!(capture.address, inputs[slot as usize].address);
            assert_eq!(capture.number as usize, number);
            assert_eq!(capture.bad_count, 0);
            assert_eq!(capture.control, *worker_mode.get_or_insert(capture.control));
            if let Some(expected) = worker { assert_eq!(capture.thread, expected); }
            worker = Some(capture.thread);
            assert_ne!(capture.thread, parent);
            assert_eq!(capture.samples.len(), FRAME_LANES);
            assert_eq!(capture.pcm.len(), FRAME_LANES);
            expected_pcm[slot as usize].extend_from_slice(&capture.pcm);
            for (lane, (bits, sample)) in capture.samples.iter().zip(capture.pcm).enumerate() {
                writeln!(csv, "{slot}\t{number}\t{lane}\t{submit_mode}\t{}\t{bits:08x}\t{sample}", capture.control).unwrap();
            }
        }
    }
    let deadline = Instant::now() + Duration::from_secs(8);
    while xma().slots.iter().any(|slot| slot.state.load(Ordering::Acquire) != SLOT_DRAINED) {
        assert!(Instant::now() < deadline, "the decoder did not drain both voices");
        std::thread::yield_now();
    }
    for (slot, expected) in expected_pcm.iter().enumerate() {
        let state = xma();
        let _ring = lock(&state.slots[slot].ring);
        let context = state.context(slot as u32).unwrap();
        assert_eq!(context.field(0, 27, 5), 20);
        // SAFETY: the ring is allocated, the voice has drained and the ring lock
        // still excludes a publication. Bound the read to the two decoded frames.
        let bytes = unsafe {
            std::slice::from_raw_parts(outputs[slot].pointer.cast::<u8>(), expected.len() * 2)
        };
        let words = bytes.chunks_exact(2).map(|word| i16::from_le_bytes([word[0], word[1]]));
        assert!(words.eq(expected.iter().copied()));
        assert!(expected.iter().any(|&sample| sample != 0));
    }
    csv.flush().unwrap();
    println!("first_rc={mode} second_rc={} worker_rc={} frames=4 compared_pcm_lanes=4096", (mode + 1) % 4, worker_mode.unwrap());
}
