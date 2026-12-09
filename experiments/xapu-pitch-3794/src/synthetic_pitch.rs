use super::*;
use opus_pure::{Application, OpusEncoder};

const RATE: u32 = 48_000;
const CHUNK: usize = 480;
const MEMORY: usize = 0x1_0000;
const OUTPUT_AT: usize = 0x8000;
const CANARY: u32 = 0x7f80_0000;

struct VoiceFixture {
    handle: *mut Connection,
    base: *mut u8,
    sequence: u32,
}

impl VoiceFixture {
    fn open(process: u32, start_pitch: f32) -> Self {
        let connect = ConnectInput {
            process,
            streams: 1,
            commands_per_stream: 2,
            memory: MEMORY as u32,
            frames_per_output: if process == DECODE_OPUS {
                0
            } else {
                CHUNK as u32
            },
            options: 0,
        };
        let mut output = ConnectOutput {
            memory: std::ptr::null_mut(),
            result_event: std::ptr::null_mut(),
        };
        let mut handle = std::ptr::null_mut();
        assert_eq!(XApuConnect(&connect, &mut output, &mut handle), S_OK);
        let mut fixture = Self {
            handle,
            base: output.memory.cast(),
            sequence: 0,
        };
        let command = Activate {
            id: fixture.id(ACTIVATE),
            channels: 1,
            init_length: 0,
            init: std::ptr::null(),
            start_pitch,
            processing_length: 0,
            processing: std::ptr::null_mut(),
        };
        fixture.run((&raw const command).cast());
        fixture
    }

    fn id(&mut self, kind: u32) -> CommandId {
        self.sequence += 1;
        CommandId {
            kind,
            stream: 0,
            sequence: self.sequence,
            options: 0,
            context: 0,
        }
    }

    fn run(&self, command: *const CommandId) -> ApuResult {
        assert_eq!(
            XApuEnqueueCommand(self.handle, command, std::ptr::null_mut()),
            S_OK
        );
        let mut result = std::mem::MaybeUninit::<ApuResult>::uninit();
        assert_eq!(XApuDequeueResult(self.handle, result.as_mut_ptr()), S_OK);
        // SAFETY: successful dequeue initialized the result.
        let result = unsafe { result.assume_init() };
        let (error, sequence) = (result.error, result.id.sequence);
        assert_eq!((error, sequence), (S_OK, self.sequence));
        result
    }

    fn submit(&mut self, input: &[u8], output_frames: usize, target: f32) -> (Vec<f32>, ApuResult) {
        let output_bytes = output_frames * 4;
        assert!(input.len() <= OUTPUT_AT && OUTPUT_AT + output_bytes + 4 <= MEMORY);
        let output = self.base.wrapping_add(OUTPUT_AT);
        // SAFETY: disjoint, bounded regions inside the live XApu connection memory.
        unsafe {
            std::ptr::copy_nonoverlapping(input.as_ptr(), self.base, input.len());
            output.write_bytes(0xff, output_bytes);
            output
                .add(output_bytes)
                .cast::<u32>()
                .write_unaligned(CANARY);
        }
        let command = Process {
            id: self.id(PROCESS),
            pitch_ramp: 0.0,
            target_pitch: target,
            first_frame: 0,
            frame_count: output_frames as u32,
            input_length: input.len() as u32,
            input: self.base,
            output_length: output_bytes as u32,
            output,
        };
        let result = self.run((&raw const command).cast());
        let (frames, bytes) = (result.frames as usize, result.output_length as usize);
        assert_eq!(bytes, frames * 4);
        assert!(bytes <= output_bytes);
        // SAFETY: reads are bounded by the successful result and by the backing memory.
        let pcm = unsafe {
            assert_eq!(
                output.add(output_bytes).cast::<u32>().read_unaligned(),
                CANARY
            );
            std::slice::from_raw_parts(output, bytes)
        };
        let samples: Vec<_> = pcm
            .chunks_exact(4)
            .map(|word| f32::from_le_bytes(word.try_into().unwrap()))
            .collect();
        assert!(samples.iter().all(|sample| sample.is_finite()));
        (samples, result)
    }
}

impl Drop for VoiceFixture {
    fn drop(&mut self) {
        assert_eq!(XApuDisconnect(self.handle), S_OK);
    }
}

fn init_trace() {
    let _ = tracing_subscriber::fmt()
        .without_time()
        .with_ansi(false)
        .with_target(false)
        .try_init();
}

fn tone(rate: u32, frames: usize) -> Vec<f32> {
    (0..frames)
        .map(|index| {
            (std::f64::consts::TAU * 1000.0 * index as f64 / f64::from(rate)).sin() as f32 * 0.25
        })
        .collect()
}

fn bytes(samples: &[f32]) -> Vec<u8> {
    samples
        .iter()
        .flat_map(|sample| sample.to_le_bytes())
        .collect()
}

fn pcm_hash(samples: &[f32]) -> u64 {
    samples
        .iter()
        .flat_map(|sample| sample.to_le_bytes())
        .fold(0xcbf2_9ce4_8422_2325, |hash, byte| {
            (hash ^ u64::from(byte)).wrapping_mul(0x100_0000_01b3)
        })
}

fn measure(samples: &[f32]) -> (f64, f64) {
    let rising: Vec<f64> = samples
        .windows(2)
        .enumerate()
        .filter_map(|(index, pair)| {
            let [a, b] = [f64::from(pair[0]), f64::from(pair[1])];
            (a <= 0.0 && b > 0.0).then(|| index as f64 - a / (b - a))
        })
        .collect();
    assert!(rising.len() > 2);
    let hz = f64::from(RATE) * (rising.len() - 1) as f64 / (rising.last().unwrap() - rising[0]);
    let rms =
        (samples.iter().map(|&x| f64::from(x).powi(2)).sum::<f64>() / samples.len() as f64).sqrt();
    (hz, rms)
}

#[test]
fn process3_separates_frequency_ratio_from_signal_level() {
    init_trace();
    for (source_rate, ratio, expected_hz) in [
        (24_000, 0.5, 1000.0),
        (24_000, 1.0, 2000.0),
        (48_000, 1.0, 1000.0),
        (48_000, 1.5, 1500.0),
    ] {
        let input = bytes(&tone(source_rate, 7501));
        let mut voice = VoiceFixture::open(CONVERT_PCM, ratio);
        let mut pcm = Vec::new();
        for index in 0..10 {
            let (output, result) =
                voice.submit(if index == 0 { &input } else { &[] }, CHUNK, ratio);
            let observed = result.pitch;
            assert_eq!(observed, ratio);
            assert_eq!(output.len(), CHUNK);
            pcm.extend(output);
        }
        let (frequency, rms) = measure(&pcm);
        assert!(
            (frequency - expected_hz).abs() < 1.0,
            "source {source_rate}, ratio {ratio}, got {frequency}"
        );
        assert!(
            (0.173..0.179).contains(&rms),
            "source {source_rate}, ratio {ratio}, got {rms}"
        );
        println!(
            "PCM_PITCH source_hz={source_rate} ratio={ratio:.3} frames={} frequency_hz={frequency:.5} rms={rms:.8} fnv1a64={:016x}",
            pcm.len(),
            pcm_hash(&pcm)
        );
    }
}

#[test]
fn process1_opus_decode_does_not_consume_pitch_fields() {
    init_trace();
    let mut opus = OpusEncoder::new(RATE as i32, 1, Application::Audio).unwrap();
    let mut packet = [0u8; 1500];
    let n = opus.encode(&tone(RATE, 960), 960, &mut packet).unwrap();
    let mut baseline = None;
    for (initial, target) in [(1.0, 1.0), (0.5, 2.0)] {
        let mut voice = VoiceFixture::open(DECODE_OPUS, initial);
        let (pcm, result) = voice.submit(&packet[..n], 960, target);
        assert_eq!(pcm.len(), 960);
        let pitch = result.pitch;
        assert_eq!(pitch, 1.0);
        if let Some(reference) = &baseline {
            assert_eq!(&bytes(&pcm), reference);
        } else {
            assert!(pcm.iter().any(|v| v.abs() > 0.04));
            baseline = Some(bytes(&pcm));
        }
        println!(
            "OPUS_DECODE_ONLY initial={initial} target={target} frames={} reported_pitch={pitch} fnv1a64={:016x}",
            pcm.len(),
            pcm_hash(&pcm)
        );
    }
}

#[test]
fn fifo_result_pitch_can_lead_the_queued_output() {
    init_trace();
    let input = tone(RATE, 2501);
    let mut voice = VoiceFixture::open(CONVERT_PCM, 1.0);
    let (head, first) = voice.submit(&bytes(&input[..1921]), CHUNK, 1.0);
    assert_eq!(bytes(&head), bytes(&input[..CHUNK]));
    let queued_before = first.state_data & 0xffff;
    assert_eq!(queued_before, 3 * CHUNK as u64);
    let (next, second) = voice.submit(&bytes(&input[1921..]), CHUNK, 2.0);
    let pitch = second.pitch;
    assert_eq!(pitch, 2.0);
    assert_eq!(bytes(&next), bytes(&input[CHUNK..2 * CHUNK]));
    let (frequency, rms) = measure(&next);
    assert!((frequency - 1000.0).abs() < 1.0);
    println!(
        "PCM_FIFO queued_before={queued_before} reported_pitch={pitch} returned_frequency_hz={frequency:.5} rms={rms:.8} fnv1a64={:016x}",
        pcm_hash(&next)
    );
}

#[test]
fn process2_opus_conversion_accepts_finite_pitch() {
    init_trace();
    let input = tone(RATE, 10 * 960);
    let mut opus = OpusEncoder::new(RATE as i32, 1, Application::Audio).unwrap();
    let mut voice = VoiceFixture::open(DECODE_CONVERT_OPUS, 0.5);
    let mut captured = Vec::new();
    for block in input.chunks_exact(960) {
        let mut packet = [0u8; 1500];
        let size = opus.encode(block, 960, &mut packet).unwrap();
        let (pcm, result) = voice.submit(&packet[..size], CHUNK, 0.5);
        let pitch = result.pitch;
        assert_eq!(pitch, 0.5);
        assert_eq!(pcm.len(), CHUNK);
        captured.extend(pcm);
    }
    let (frequency, rms) = measure(&captured[2 * CHUNK..]);
    assert!((frequency - 500.0).abs() < 8.0, "observed {frequency}");
    assert!((0.12..0.23).contains(&rms), "observed {rms}");
    println!(
        "OPUS_CONVERT frames={} pitch=0.5 frequency_hz={frequency:.5} rms={rms:.8} fnv1a64={:016x}",
        captured.len(),
        pcm_hash(&captured)
    );
}
