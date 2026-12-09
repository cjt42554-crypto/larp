//! Measure ordinary mono reverb through the public CHAD HLE submit entry point.
use super::*;
use std::io::{BufRead, Write};
use std::time::Instant;

const PERIOD: usize = 64;
const PERIODS_PER_BATCH: usize = 8;
const BLOCK: usize = BLOCK_SIZE;
const FFT_SIZE: usize = BLOCK * 2;
const MAX_ERROR: f64 = 2e-6;
type Tap = (usize, f64);

#[repr(C)]
struct Timespec {
    sec: std::ffi::c_long,
    nsec: std::ffi::c_long,
}
unsafe extern "C" {
    fn clock_gettime(clock: std::ffi::c_int, time: *mut Timespec) -> std::ffi::c_int;
}

fn thread_time_ns() -> u64 {
    // Linux x86-64 CLOCK_THREAD_CPUTIME_ID. The worker stays on one test thread.
    let mut now = Timespec { sec: 0, nsec: 0 };
    // SAFETY: now is initialized, writable and has the native timespec layout.
    assert_eq!(unsafe { clock_gettime(3, &mut now) }, 0);
    now.sec as u64 * 1_000_000_000 + now.nsec as u64
}

fn impulse_response(partition: usize) -> Vec<Tap> {
    let amp = (32 - (partition % 17)) as f64 / 1024.0;
    // Equal-gain adjacent taps cancel at the omitted Nyquist bin.
    [
        (BLOCK, amp),
        (BLOCK - 2, -amp * 0.5),
        (
            BLOCK + 2 * ((partition * 37 + 13) % (BLOCK / 2 - 1)),
            amp * 0.25,
        ),
        (2 * ((partition * 59 + 23) % (BLOCK / 2)), amp * 0.125),
        (FFT_SIZE - 2, -amp * 0.125),
    ]
    .into_iter()
    .flat_map(|(offset, gain)| [(offset, gain), (offset + 1, gain)])
    .collect()
}

fn spectra(partitions: &[Vec<Tap>]) -> Vec<f32> {
    let mut result = Vec::with_capacity(partitions.len() * FFT_SIZE);
    for taps in partitions {
        for bin in 0..BLOCK {
            let frequency = -(std::f64::consts::TAU / FFT_SIZE as f64) * bin as f64;
            let (real, imaginary) =
                taps.iter()
                    .fold((0.0, 0.0), |(real, imaginary), &(sample, gain)| {
                        let (sin, cos) = (frequency * sample as f64).sin_cos();
                        (real + gain * cos, imaginary + gain * sin)
                    });
            result.extend([real as f32, imaginary as f32]);
        }
    }
    result
}

fn source_period() -> Vec<f32> {
    let mut state = 0x6f41_35b2_71a0_8c57_u64;
    (0..PERIOD * BLOCK)
        .map(|_| {
            state ^= state << 13;
            state ^= state >> 7;
            state ^= state << 17;
            ((state >> 49) as i32 - 16384) as f32 / 32768.0
        })
        .collect()
}

fn gains(block: usize) -> [f32; 2] {
    [
        [1.0, 1.0],
        [0.25, 0.75],
        [-0.5, 1.25],
        [1.0, 0.0],
        [0.0, 1.0],
    ][block % 5]
}

fn direct_reference(input: &[f32], partitions: &[Vec<Tap>]) -> Vec<f64> {
    let mut period = vec![0.0; PERIOD * BLOCK];
    for (block_index, output) in period.chunks_exact_mut(BLOCK).enumerate() {
        for (delay, taps) in partitions.iter().enumerate() {
            let previous = (PERIOD + block_index - delay) % PERIOD;
            let block = &input[previous * BLOCK..(previous + 1) * BLOCK];
            for (sample, value) in block.iter().enumerate() {
                for &(tap, gain) in taps {
                    let out_index = (sample + tap) % FFT_SIZE;
                    if out_index >= BLOCK {
                        output[out_index - BLOCK] += f64::from(*value) * gain;
                    }
                }
            }
        }
        let [start, end] = gains(block_index).map(f64::from);
        for (index, sample) in output.iter_mut().enumerate() {
            // The CHAD inverse uses 2/N and consumes the second half of each output block.
            *sample *= 2.0 * (start + (end - start) * index as f64 / BLOCK as f64);
        }
    }
    period
}

fn hash(values: &[f32]) -> u64 {
    values
        .iter()
        .flat_map(|sample| sample.to_le_bytes())
        .fold(0xcbf2_9ce4_8422_2325, |state, byte| {
            (state ^ u64::from(byte)).wrapping_mul(0x100_0000_01b3)
        })
}

struct LiveStream {
    _memory: Vec<u8>,
    connection: *mut Dsp,
    stream: *mut Stream,
    status: *const Status,
}

impl LiveStream {
    fn open(ir: &[f32]) -> Self {
        let mut memory = vec![0_u8; 0x1_0000];
        let mut connection = std::ptr::null_mut();
        let mut stream = std::ptr::null_mut();
        let mut status = std::ptr::null();
        assert_eq!(
            XDspConnectWithMaximumStreamLimit(
                memory.as_mut_ptr().cast(),
                memory.len() as u32,
                4,
                2,
                1,
                &mut connection
            ),
            S_OK
        );
        assert_eq!(
            XDspActivate(
                connection,
                &test_desc(CONVOLUTION, BLOCK as u32, 1, ir),
                &mut status,
                &mut stream
            ),
            S_OK
        );
        // SAFETY: the checked activation returned this stream and the fixture owns it.
        assert!(unsafe { (*stream).convolution.is_some() });
        Self {
            _memory: memory,
            connection,
            stream,
            status,
        }
    }

    fn submit(&mut self, input: &[f32], output: &mut [f32]) -> u32 {
        let mut ticket = 0;
        for (index, (block_in, block_out)) in input
            .chunks_exact(BLOCK)
            .zip(output.chunks_exact_mut(BLOCK))
            .enumerate()
        {
            let descriptor = Command {
                gains: gains(index),
                input: block_in.as_ptr(),
                output: block_out.as_mut_ptr(),
                reserved: 0,
            };
            assert_eq!(
                XDspSubmitCommand(self.stream, &descriptor, &mut ticket),
                S_OK
            );
        }
        ticket
    }

    fn verify_status(&self, ticket: u32) {
        // SAFETY: this stream and its status block belong to this test thread.
        let status = unsafe { &*self.status };
        assert_eq!(
            (status.submitted, status.completed, status.result),
            (ticket, ticket, S_OK)
        );
    }
}

impl Drop for LiveStream {
    fn drop(&mut self) {
        assert_eq!(XDspDeactivate(self.stream), S_OK);
        assert_eq!(XDspDisconnect(self.connection), S_OK);
    }
}

#[test]
#[ignore = "opt-in resident worker for a synthetic release timing comparison"]
fn measure_reverb() {
    let count = std::env::var("DSP_TIMING_PARTITIONS")
        .unwrap()
        .parse::<usize>()
        .unwrap();
    assert!([1, 13, 64].contains(&count));
    let partitions: Vec<_> = (0..count).map(impulse_response).collect();
    let ir = spectra(&partitions);
    let mut stream = LiveStream::open(&ir);
    let input = source_period();
    let mut output = vec![f32::NAN; input.len()];
    let reference = direct_reference(&input, &partitions);
    assert!(reference.iter().any(|sample| sample.abs() > 0.01));
    let ramp: Vec<_> = (0..PERIOD).flat_map(gains).collect();
    let mut ticket = stream.submit(&input, &mut output);
    assert_eq!(ticket, PERIOD as u32);
    stream.verify_status(ticket);

    println!(
        "DSP_READY\t{count}\t{}\t{}\t{}\t{:016x}\t{:016x}\t{:016x}",
        PERIOD * PERIODS_PER_BATCH,
        std::is_x86_feature_detected!("avx2"),
        std::is_x86_feature_detected!("fma"),
        hash(&input),
        hash(&ir),
        hash(&ramp),
    );
    std::io::stdout().flush().unwrap();
    for request in std::io::stdin().lock().lines() {
        if request.unwrap() == "exit" {
            break;
        }
        let mut elapsed_cpu = 0;
        let mut elapsed_wall = 0;
        let mut max_error = 0.0_f64;
        let mut digest = None;
        for _ in 0..PERIODS_PER_BATCH {
            output.fill(f32::NAN);
            let cpu_start = thread_time_ns();
            let wall_start = Instant::now();
            let observed_ticket = stream.submit(&input, &mut output);
            elapsed_wall += wall_start.elapsed().as_nanos();
            elapsed_cpu += thread_time_ns() - cpu_start;
            ticket += PERIOD as u32;
            assert_eq!(observed_ticket, ticket);
            stream.verify_status(ticket);
            for (&got, &want) in output.iter().zip(&reference) {
                assert!(got.is_finite());
                max_error = max_error.max((f64::from(got) - want).abs());
            }
            assert!(
                max_error <= MAX_ERROR,
                "partitions {count}, error {max_error}"
            );
            let current = hash(&output);
            assert_eq!(current, *digest.get_or_insert(current));
        }
        println!(
            "DSP_TIMING\t{elapsed_cpu}\t{elapsed_wall}\t{max_error:.15e}\t{:016x}\t{ticket}",
            digest.unwrap()
        );
        std::io::stdout().flush().unwrap();
    }
}
