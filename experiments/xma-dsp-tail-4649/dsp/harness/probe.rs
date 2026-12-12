//! Synthetic workload for the exact archived activation and submit routines.
use std::hint::black_box;
use std::ptr::null_mut;
use std::time::Instant;

use super::fft::FFT_SIZE;
use super::{
    BLOCK_SIZE, CONVOLUTION, Command, Dsp, S_OK, Status, Stream, StreamDesc, XDspActivate,
    XDspConnectWithMaximumStreamLimit, XDspDeactivate, XDspDisconnect, XDspSubmitCommand,
};

const BLOCK: usize = BLOCK_SIZE;
const PERIOD: usize = 8;
const SHAPES: usize = 5;
const PEAK_LIMIT: f64 = 5e-5;
const RMS_LIMIT: f64 = 2e-5;
const GAINS: [[f32; 2]; 8] = [
    [1.0, 1.0], [0.25, 0.75], [-0.5, 1.25], [1.0, 0.0],
    [0.0, 1.0], [0.937, -0.312], [-1.0, 1.0], [0.643, 0.089],
];

struct Session {
    _memory: Vec<u8>,
    connection: *mut Dsp,
    stream: *mut Stream,
    status: *const Status,
}

impl Session {
    fn new(ir: &[f32]) -> Self {
        let mut memory = vec![0; 0x1_0000];
        let (mut connection, mut stream, mut status) = (null_mut(), null_mut(), std::ptr::null());
        assert_eq!(
            XDspConnectWithMaximumStreamLimit(
                memory.as_mut_ptr().cast(),
                memory.len() as u32,
                128,
                1,
                1,
                &mut connection,
            ),
            S_OK,
        );
        let desc = StreamDesc {
            kind: CONVOLUTION,
            options: 0,
            frames: BLOCK as u32,
            channels: 1,
            ir_floats: ir.len().try_into().unwrap(),
            ir: ir.as_ptr(),
        };
        assert_eq!(XDspActivate(connection, &desc, &mut status, &mut stream), S_OK);
        assert!(!stream.is_null() && !status.is_null());
        // SAFETY: activation returned a live stream owned by this session.
        assert!(unsafe { (*stream).convolution.is_some() });
        Self { _memory: memory, connection, stream, status }
    }

    fn prime(&mut self, input: &[[f32; BLOCK]; PERIOD]) {
        // SAFETY: the session owns the stream and this thread is its only submitter.
        unsafe { (*self.stream).convolution.as_mut().unwrap().seed_periodic_history(input) };
    }

    fn submit(&self, input: &[f32; BLOCK], output: &mut [f32], phase: usize) -> (i32, u32) {
        let command = Command {
            gains: GAINS[phase % GAINS.len()],
            input: input.as_ptr(),
            output: output.as_mut_ptr(),
            reserved: 0,
        };
        let mut ticket = 0;
        (XDspSubmitCommand(self.stream, &command, &mut ticket), ticket)
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        assert_eq!(XDspDeactivate(self.stream), S_OK);
        assert_eq!(XDspDisconnect(self.connection), S_OK);
    }
}

pub(crate) fn simd_present() -> bool {
    #[cfg(target_arch = "x86_64")]
    {
        std::is_x86_feature_detected!("avx2") && std::is_x86_feature_detected!("fma")
    }
    #[cfg(not(target_arch = "x86_64"))]
    {
        false
    }
}

struct Workload {
    count: usize,
    stride: usize,
}

impl Workload {
    fn active(&self, delay: usize) -> bool {
        match self.stride {
            0 => false,
            1 => true,
            // Drop delay 0 and retain later positions, including both ring segments.
            4 => delay % 4 != 0,
            _ => unreachable!("expected IR stride 0, 1, or 4"),
        }
    }

    fn active_count(&self) -> usize {
        (0..self.count).filter(|&delay| self.active(delay)).count()
    }

    fn weight(&self, delay: usize) -> f64 {
        (-(3.0 * delay as f64) / self.count as f64).exp() / (self.count as f64).sqrt()
    }

    fn impulse(&self) -> Vec<f32> {
        let shapes: [Vec<f64>; SHAPES] = std::array::from_fn(|shape| {
            (0..BLOCK)
                .flat_map(|bin| {
                    let angle = -std::f64::consts::TAU * bin as f64 / FFT_SIZE as f64;
                    let mut re = 0.0;
                    let mut im = 0.0;
                    for (offset, gain) in tap_shape(shape) {
                        let (sin, cos) = (angle * offset as f64).sin_cos();
                        re += gain * cos;
                        im += gain * sin;
                    }
                    [re, im]
                })
                .collect()
        });
        let mut ir = vec![0.; self.count * FFT_SIZE];
        for delay in (0..self.count).filter(|&delay| self.active(delay)) {
            let weight = self.weight(delay);
            for (value, shape) in ir[delay * FFT_SIZE..(delay + 1) * FFT_SIZE]
                .iter_mut()
                .zip(&shapes[delay % SHAPES])
            {
                *value = (shape * weight) as f32;
            }
        }
        ir
    }
}

fn tap_shape(shape: usize) -> [(usize, f64); 6] {
    // Pairs at opposite parities make the unused real Nyquist bin exactly zero.
    let offset = 2 * (shape * 37 + 13);
    let late = BLOCK + 2 * (shape * 31 + 11);
    [
        (BLOCK, 0.125), (BLOCK + 1, 0.125),
        (offset, -0.0625), (offset + 1, -0.0625),
        (late, 0.03125), (late + 1, 0.03125),
    ]
}

fn samples(phase: usize) -> [f32; BLOCK] {
    let mut block = [0.0f32; BLOCK];
    if phase == 0 {
        block[0] = 0.5;
        block[BLOCK - 1] = -0.25;
    } else if phase == 1 {
        for (i, x) in block.iter_mut().enumerate() {
            *x = if i % 2 == 0 { 0.5 } else { -0.125 };
        }
    } else {
        let mut seed = 0x6f41_35b2_71a0_8c57_u64 ^ phase as u64;
        for x in &mut block {
            seed ^= seed << 13;
            seed ^= seed >> 7;
            seed ^= seed << 17;
            *x = ((seed >> 49) as i32 - 16384) as f32 / 32768.0;
        }
    }
    block
}

fn add_taps(
    output: &mut [f64; BLOCK],
    source: &[f32; BLOCK],
    shape: usize,
    weight: f64,
) {
    // A CHAD partition keeps the second half of the circular convolution
    // of its taps and a zero-padded input block.
    for (offset, gain) in tap_shape(shape) {
        let gain = gain * weight;
        for (index, &sample) in source.iter().enumerate() {
            let position = (offset + index) % FFT_SIZE;
            if position >= BLOCK {
                output[position - BLOCK] += f64::from(sample) * gain;
            }
        }
    }
}

#[derive(Default)]
struct Error {
    peak: f64,
    signal: f64,
    squared_error: f64,
    squared_signal: f64,
    samples: usize,
}

impl Error {
    fn observe(&mut self, output: &[f32], expected: &[f64; BLOCK], block: usize) {
        let [start, end] = GAINS[block % GAINS.len()].map(f64::from);
        for (i, (&y, &want)) in output.iter().zip(expected).enumerate() {
            assert!(y.is_finite(), "nonfinite output at block {block} sample {i}");
            // IFFT_SCALE in CHAD is 2/N for a conjugate-symmetric spectrum.
            let want = 2.0 * want * (start + (end - start) * i as f64 / BLOCK as f64);
            let delta = f64::from(y) - want;
            self.peak = self.peak.max(delta.abs());
            self.signal = self.signal.max(want.abs());
            self.squared_error += delta * delta;
            self.squared_signal += want * want;
            self.samples += 1;
        }
    }

    fn report(&self, mode: &str, load: &Workload) {
        let (peak, rms) = if self.signal == 0.0 {
            assert_eq!(self.peak, 0.0, "silent waveform has a nonzero output");
            (0., 0.)
        } else {
            (self.peak / self.signal, (self.squared_error / self.squared_signal).sqrt())
        };
        println!(
            "{mode}\t{}\t{}\t{}\t{}\t{peak:.9e}\t{rms:.9e}",
            load.count, load.stride, load.active_count(), self.samples,
        );
        assert!(peak < PEAK_LIMIT && rms < RMS_LIMIT, "{mode}: peak {peak}, RMS {rms}");
    }
}

fn observe(
    error: &mut Error,
    session: &Session,
    input: &[f32; BLOCK],
    reference: &[f64; BLOCK],
    block: usize,
) {
    let mut output = [f32::NAN; BLOCK + 1];
    let (result, ticket) = session.submit(input, &mut output, block);
    assert_eq!((result, ticket), (S_OK, block as u32 + 1));
    // SAFETY: this session owns the live status and submits on this thread.
    let status = unsafe { &*session.status };
    assert_eq!((status.submitted, status.completed, status.result), (ticket, ticket, S_OK));
    assert!(output[BLOCK].is_nan(), "wrote past the supplied output block");
    error.observe(&output[..BLOCK], reference, block);
}

fn check_stream(load: Workload) {
    let session = Session::new(&load.impulse());
    let silence = [0.; BLOCK];
    let input: [[f32; BLOCK]; 12] = std::array::from_fn(samples);
    let mut error = Error::default();
    for block in 0..input.len() + load.count + 2 {
        let mut expected = [0.; BLOCK];
        for delay in (0..load.count).filter(|&delay| load.active(delay)) {
            if let Some(source) = block.checked_sub(delay).and_then(|i| input.get(i)) {
                add_taps(&mut expected, source, delay % SHAPES, load.weight(delay));
            }
        }
        let mut dirty = *input.get(block).unwrap_or(&silence);
        if block == 0 {
            dirty[13] = f32::NAN;
            dirty[14] = f32::INFINITY;
            dirty[15] = f32::NEG_INFINITY;
        }
        observe(&mut error, &session, &dirty, &expected, block);
    }
    error.report("stream", &load);
}

fn check_periodic(load: Workload) {
    let mut session = Session::new(&load.impulse());
    let input = std::array::from_fn(samples);
    session.prime(&input);
    let mut weight = [[0.; SHAPES]; PERIOD];
    for delay in (0..load.count).filter(|&delay| load.active(delay)) {
        weight[delay % PERIOD][delay % SHAPES] += load.weight(delay);
    }
    let mut error = Error::default();
    for block in 0..2 * PERIOD {
        let mut reference = [0.; BLOCK];
        for (delay, weights) in weight.iter().enumerate() {
            let phase = (block + PERIOD - delay) % PERIOD;
            for (shape, &weight) in weights.iter().enumerate() {
                add_taps(&mut reference, &input[phase], shape, weight);
            }
        }
        observe(&mut error, &session, &input[block % PERIOD], &reference, block);
    }
    error.report("periodic", &load);
}

pub(crate) fn check() {
    eprintln!("avx2_and_fma={}", simd_present());
    println!("mode\tpartitions\tstride\tactive\tsamples\trelative_peak\trelative_rms");
    for (count, stride) in [(1, 1), (2, 4), (13, 1), (64, 1), (257, 4), (5, 0)] {
        check_stream(Workload { count, stride });
    }
    for (count, stride) in [
        (1, 1), (8, 1), (32, 1), (64, 1), (257, 1), (257, 4),
        (1024, 1), (1024, 4), (6000, 1), (6000, 4),
    ] {
        check_periodic(Workload { count, stride });
    }
}

pub(crate) fn bench(count: usize, stride: usize, iterations: usize) {
    assert!(count > 0 && iterations > 0);
    let load = Workload { count, stride };
    let input = std::array::from_fn(samples);
    let mut session = Session::new(&load.impulse());
    session.prime(&input);
    let mut output = [0.0; BLOCK];
    let warm = 2 * PERIOD;
    for block in 0..warm {
        assert_eq!(session.submit(&input[block % PERIOD], &mut output, block).0, S_OK);
    }

    let start = Instant::now();
    for block in warm..warm + iterations {
        let result = session.submit(black_box(&input[block % PERIOD]), &mut output, block);
        black_box((result, &output));
    }
    let elapsed = start.elapsed().as_nanos();
    // SAFETY: this session owns the live status and submits on this thread.
    assert_eq!(unsafe { (*session.status).completed }, (warm + iterations) as u32);
    assert!(output.iter().all(|x| x.is_finite()) && output.iter().any(|x| *x != 0.0));
    println!("{elapsed}\t{iterations}\t{}", load.active_count());
}
