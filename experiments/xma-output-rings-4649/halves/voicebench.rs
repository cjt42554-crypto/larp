//! Local benchmark included by both copies of audio.rs in test builds.
use super::*;

const PACKET_BITS: usize = 8 * xma::PACKET_BYTES;
const SILENT_FRAME: &[u8] = &[0x00, 0x3f, 0x00, 0x00];

#[repr(C)]
struct Timespec {
    seconds: i64,
    nanoseconds: i64,
}

unsafe extern "C" {
    fn clock_gettime(id: i32, time: *mut Timespec) -> i32;
}

fn thread_cpu_ns() -> u64 {
    const CLOCK_THREAD_CPUTIME_ID: i32 = 3;
    let mut time = Timespec {
        seconds: 0,
        nanoseconds: 0,
    };
    // SAFETY: on Linux x86-64 timespec is two signed 64-bit fields.
    assert_eq!(
        unsafe { clock_gettime(CLOCK_THREAD_CPUTIME_ID, &mut time) },
        0
    );
    time.seconds as u64 * 1_000_000_000 + time.nanoseconds as u64
}

struct PassTime {
    wall_ns: u64,
    cpu_ns: u64,
}

fn time_pass(run: impl FnOnce()) -> PassTime {
    let cpu = thread_cpu_ns();
    let wall = Instant::now();
    run();
    let wall_ns = wall.elapsed().as_nanos() as u64;
    let cpu_ns = thread_cpu_ns() - cpu;
    PassTime { wall_ns, cpu_ns }
}

fn quantiles(values: impl Iterator<Item = u64>) -> (u64, u64) {
    let mut values: Vec<_> = values.collect();
    assert!(!values.is_empty());
    values.sort_unstable();
    let at = |pct: usize| values[(values.len() * pct).div_ceil(100) - 1];
    (at(50), at(95))
}

#[derive(Clone, Copy)]
struct Frame<'a> {
    bytes: &'a [u8],
    bits: usize,
}

impl<'a> Frame<'a> {
    fn new(bytes: &'a [u8]) -> Self {
        let bits = (usize::from(bytes[0]) << 7) | (usize::from(bytes[1]) >> 1);
        assert_eq!(bytes.len(), bits.div_ceil(8));
        Self { bytes, bits }
    }

    fn packets(self, packets: usize, density: usize) -> Vec<u8> {
        assert!((1..=63).contains(&density));
        assert!(density * self.bits + 32 <= PACKET_BITS);
        let mut stream = vec![0xffu8; packets * xma::PACKET_BYTES];
        for packet in stream.chunks_exact_mut(xma::PACKET_BYTES) {
            packet[..4].copy_from_slice(&((density as u32) << 26).to_be_bytes());
            for frame in 0..density {
                let start = 32 + frame * self.bits;
                for bit in 0..self.bits {
                    let at = start + bit;
                    let mask = 0x80 >> (at % 8);
                    let set = if bit + 1 == self.bits {
                        frame + 1 < density
                    } else {
                        self.bytes[bit / 8] & (0x80 >> (bit % 8)) != 0
                    };
                    if set {
                        packet[at / 8] |= mask;
                    } else {
                        packet[at / 8] &= !mask;
                    }
                }
            }
        }
        stream
    }
}

struct ApuBlock {
    ptr: *mut c_void,
    address: u32,
    len: usize,
}

impl ApuBlock {
    fn new(len: usize) -> Self {
        let (mut ptr, mut address) = (std::ptr::null_mut(), 0);
        assert_eq!(
            ApuAlloc(&mut ptr, &mut address, len.try_into().unwrap(), 0x800, 1),
            S_OK
        );
        Self { ptr, address, len }
    }

    fn input(data: &[u8]) -> Self {
        let block = Self::new(data.len());
        // SAFETY: the newly allocated block is separate from data and large enough.
        unsafe { std::ptr::copy_nonoverlapping(data.as_ptr(), block.ptr.cast(), data.len()) };
        block
    }

    fn bytes(&self) -> &[u8] {
        // SAFETY: the ring is idle after the local, synchronous worker pass.
        unsafe { std::slice::from_raw_parts(self.ptr.cast(), self.len) }
    }

    fn packets(&self) -> u32 {
        (self.len / xma::PACKET_BYTES).try_into().unwrap()
    }
}

impl Drop for ApuBlock {
    fn drop(&mut self) {
        ApuFree(self.ptr);
    }
}

struct Scenario {
    channels: usize,
    audible: bool,
    voices: usize,
    packets: usize,
    density: usize,
    loops: u32,
    swap: bool,
}

impl Scenario {
    fn named(name: &str) -> Self {
        let (channels, voices, packets, density, loops, swap) = match name {
            "mono-live" => (1, 1, 640, 1, 0, false),
            "mono-live-8" => (1, 8, 80, 1, 0, false),
            "stereo-midpoint" => (2, 1, 384, 6, 0, false),
            "mono6" => (1, 1, 384, 6, 0, false),
            "mono60" => (1, 1, 40, 60, 0, false),
            "stereo6" => (2, 1, 384, 6, 0, false),
            "stereo29" => (2, 1, 80, 29, 0, false),
            "stereo-loop" => (2, 1, 192, 12, 4, true),
            "stereo-8" => (2, 8, 24, 12, 0, true),
            _ => panic!("unknown voice benchmark scenario {name}"),
        };
        Self {
            channels,
            audible: channels == 2 || name.starts_with("mono-live"),
            voices,
            packets,
            density,
            loops,
            swap,
        }
    }

    fn frames(&self) -> u32 {
        (self.packets * self.density) as u32 + self.loops * 7
    }

    fn blocks(&self) -> usize {
        let trim =
            usize::from(self.loops != 0) * xma::SUBFRAME_SAMPLES * (2 * self.loops as usize + 1);
        let samples = self.frames() as usize * xma::FRAME_SAMPLES - trim + xma::FRAME_SAMPLES / 2;
        (samples * self.channels).div_ceil(SAMPLES_PER_BLOCK)
    }
}

struct Buffers {
    input: ApuBlock,
    second: Option<ApuBlock>,
    output: ApuBlock,
}

struct Fixture {
    scenario: Scenario,
    frame_bits: usize,
    ring_blocks: usize,
    xma: Xma,
    _words: Vec<[u32; 16]>,
    buffers: Vec<Buffers>,
    busy: Vec<u32>,
    blocks_written: Vec<usize>,
}

impl Fixture {
    fn new(
        scenario: Scenario,
        positive: Frame<'_>,
        negative: Frame<'_>,
        ring_blocks: usize,
    ) -> Self {
        assert_eq!(positive.bits, negative.bits);
        let voices = scenario.voices;
        let mut words = vec![[0; 16]; voices];
        let xma = Xma {
            array: words.as_mut_ptr() as usize,
            slots: (0..voices).map(|_| Slot::default()).collect(),
        };
        let buffers = (0..voices)
            .map(|index| {
                let (first, second) = if index % 2 == 0 {
                    (positive, negative)
                } else {
                    (negative, positive)
                };
                let split = if scenario.swap {
                    scenario.packets / 2
                } else {
                    scenario.packets
                };
                Buffers {
                    input: ApuBlock::input(&first.packets(split, scenario.density)),
                    second: scenario.swap.then(|| {
                        ApuBlock::input(&second.packets(scenario.packets - split, scenario.density))
                    }),
                    output: ApuBlock::new(ring_blocks * BLOCK_BYTES),
                }
            })
            .collect();
        Self {
            scenario,
            frame_bits: positive.bits,
            ring_blocks,
            xma,
            _words: words,
            buffers,
            busy: Vec::with_capacity(voices),
            blocks_written: vec![0; voices],
        }
    }

    fn enable(&self, index: usize) {
        let scenario = &self.scenario;
        let buffer = &self.buffers[index];
        let context = self.xma.context(index as u32).unwrap();
        for word in 0..16 {
            context.set(word, 0);
        }
        let valid = if scenario.swap { 3 } else { 1 };
        context.set(
            0,
            buffer.input.packets()
                | scenario.loops << 12
                | valid << 20
                | (self.ring_blocks as u32) << 22,
        );
        context.set(
            1,
            1 << 31 | ((scenario.channels - 1) as u32) << 29 | 3 << 27,
        );
        context.set(5, buffer.input.address);
        context.set(7, buffer.output.address);
        if let Some(second) = &buffer.second {
            context.set_field(1, 0, 12, second.packets());
            context.set(6, second.address);
        }
        if scenario.loops != 0 {
            // Loop frame indices 2 to 8 inclusive. Keep three subframes in
            // the end frame and skip one in the start frame after the jump.
            context.set(3, (32 + self.frame_bits * 2) as u32);
            context.set(4, (32 + self.frame_bits * 8) as u32);
            context.set_field(1, 12, 2, 2);
            context.set_field(1, 17, 3, 1);
            context.set_field(1, 24, 3, 1);
        }
        self.xma.enable(index as u32);
    }

    fn run(&mut self, mut capture: Option<&mut [Vec<u8>]>, times: &mut Vec<PassTime>) {
        self.blocks_written.fill(0);
        for index in 0..self.scenario.voices {
            self.enable(index);
        }
        let ring_blocks = self.ring_blocks;
        // The decoder thread cannot access the fixture's local contexts.
        // Run the same worker passes synchronously on the test thread.
        for _ in 0..(self.scenario.blocks().div_ceil(ring_blocks) + 3) {
            times.push(time_pass(|| self.xma.pump(&mut self.busy)));

            let mut drained = true;
            for (index, buffer) in self.buffers.iter().enumerate() {
                let context = self.xma.context(index as u32).unwrap();
                let read = context.field(9, 0, 5) as usize;
                let write = context.field(0, 27, 5) as usize;
                let count = if context.field(1, 31, 1) == 0 {
                    assert_eq!(read, write);
                    ring_blocks
                } else {
                    (write + ring_blocks - read) % ring_blocks
                };
                if let Some(streams) = capture.as_deref_mut() {
                    let ring = buffer.output.bytes();
                    let head = count.min(ring_blocks - read);
                    streams[index]
                        .extend_from_slice(&ring[read * BLOCK_BYTES..(read + head) * BLOCK_BYTES]);
                    streams[index].extend_from_slice(&ring[..(count - head) * BLOCK_BYTES]);
                }
                self.blocks_written[index] += count;
                // The synthetic reader consumes every published block.
                // Reader work and wakeups are outside the measured pass.
                if count != 0 {
                    context.set_field(9, 0, 5, write as u32);
                    context.set_field(1, 31, 1, 1);
                }
                drained &= self.xma.slots[index].state.load(Ordering::Relaxed) == SLOT_DRAINED;
            }
            if drained {
                break;
            }
        }
        for (index, slot) in self.xma.slots.iter().enumerate() {
            assert_eq!(slot.state.load(Ordering::Relaxed), SLOT_DRAINED);
            let context = self.xma.context(index as u32).unwrap();
            assert_eq!(context.field(0, 12, 8), 0, "all loops consumed");
            assert_eq!(context.field(0, 20, 2), 0, "all inputs consumed");
            assert_eq!(context.field(4, 31, 1), u32::from(self.scenario.swap));
            assert_eq!(
                context.field(2, 26, 5),
                INPUT_INVALID,
                "clean stream exhausted"
            );
            let guard = lock(&slot.voice);
            let voice = guard.as_ref().unwrap();
            assert_eq!(voice.trace.frames, self.scenario.frames());
            assert_eq!(voice.trace.bad_frames, 0);
            assert_eq!(
                voice.trace.produced,
                self.scenario.blocks() * SAMPLES_PER_BLOCK / self.scenario.channels
            );
            assert_eq!(self.blocks_written[index], self.scenario.blocks());
            assert_eq!(voice.trace.peak > 0, self.scenario.audible);
        }
    }
}

#[test]
#[ignore = "native integration benchmark"]
fn xma_voice_integration_bench() {
    let name = std::env::var("VOICEBENCH_CASE").unwrap();
    let scenario = Scenario::named(&name);
    let data = if name.starts_with("mono-live") || name == "stereo-midpoint" {
        let directory = std::env::var_os("VOICEBENCH_FRAMES").unwrap();
        let directory = std::path::Path::new(&directory);
        let file = if scenario.channels == 1 { "active-mono.bin" } else { "stereo-midpoint.bin" };
        let bytes = std::fs::read(directory.join(file)).unwrap();
        [bytes.clone(), bytes]
    } else if scenario.channels == 2 {
        let directory = std::env::var_os("VOICEBENCH_FRAMES").unwrap();
        let directory = std::path::Path::new(&directory);
        [
            std::fs::read(directory.join("stereo-frame-valid.bin")).unwrap(),
            std::fs::read(directory.join("stereo-inverted-valid.bin")).unwrap(),
        ]
    } else {
        [SILENT_FRAME.to_vec(), SILENT_FRAME.to_vec()]
    };
    let selected = |name, default: &str| {
        std::env::var(name)
            .unwrap_or_else(|_| default.into())
            .parse::<usize>()
            .unwrap()
    };
    let rings = selected("VOICEBENCH_RING_BLOCKS", "31");
    let rounds = selected("VOICEBENCH_ROUNDS", "1");
    assert!((1..=31).contains(&rings));
    assert!(rounds > 0);
    let ticks_per_run = scenario.blocks().div_ceil(rings) + 3;
    let mut times = Vec::with_capacity(ticks_per_run * rounds);
    let mut fixture = Fixture::new(scenario, Frame::new(&data[0]), Frame::new(&data[1]), rings);
    if let Some(directory) = std::env::var_os("VOICEBENCH_DUMP") {
        let directory = std::path::Path::new(&directory);
        std::fs::create_dir_all(directory).unwrap();
        let mut pcm = vec![Vec::new(); fixture.scenario.voices];
        fixture.run(Some(&mut pcm), &mut times);
        for (index, pcm) in pcm.iter().enumerate() {
            std::fs::write(directory.join(format!("{name}-{index}.pcm")), pcm).unwrap();
        }
    }
    fixture.run(None, &mut times); // Initialize codec tables before taking measurements.
    times.clear();
    for _ in 0..rounds {
        fixture.run(None, &mut times);
    }
    let wall_ns: u64 = times.iter().map(|p| p.wall_ns).sum();
    let cpu_ns: u64 = times.iter().map(|p| p.cpu_ns).sum();
    let (wall50, wall95) = quantiles(times.iter().map(|p| p.wall_ns));
    let (cpu50, cpu95) = quantiles(times.iter().map(|p| p.cpu_ns));
    let clock_control: Vec<_> = (0..512)
        .map(|_| time_pass(|| std::hint::black_box(())))
        .collect();
    let (clock_wall50, clock_wall95) = quantiles(clock_control.iter().map(|p| p.wall_ns));
    let (clock_cpu50, clock_cpu95) = quantiles(clock_control.iter().map(|p| p.cpu_ns));
    let scenario = &fixture.scenario;
    println!(
        "VOICEBENCH case={name} voices={} frames={} blocks={} rings={rings} rounds={rounds} ticks={} wall_ns={wall_ns} cpu_ns={cpu_ns} wall50={wall50} wall95={wall95} cpu50={cpu50} cpu95={cpu95} clock_wall50={clock_wall50} clock_wall95={clock_wall95} clock_cpu50={clock_cpu50} clock_cpu95={clock_cpu95}",
        scenario.voices,
        scenario.voices * scenario.frames() as usize,
        scenario.voices * scenario.blocks(),
        times.len(),
    );
}
