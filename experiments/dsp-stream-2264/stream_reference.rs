//! Local finite-input parity check through the chad.dll HLE exports.
use super::*;

type Tap = (usize, f64);
const INPUT_BLOCKS: usize = 12;
const BLOCK: usize = BLOCK_SIZE;
const N: usize = 2 * BLOCK;

fn signed_pairs(partition: usize) -> Vec<Tap> {
    let amp = (32 - (partition % 17)) as f64 / 1024.0;
    // Every opposite-parity tap pair has equal gains. The omitted
    // Nyquist bin of the real guest partition is therefore exactly zero.
    [
        (BLOCK, amp),
        (BLOCK - 2, -amp * 0.5),
        (
            BLOCK + 2 * ((partition * 37 + 13) % (BLOCK / 2 - 1)),
            amp * 0.25,
        ),
        (2 * ((partition * 59 + 23) % (BLOCK / 2)), amp * 0.125),
        (N - 2, -amp * 0.125),
    ]
    .into_iter()
    .flat_map(|(offset, gain)| [(offset, gain), (offset + 1, gain)])
    .collect()
}

fn ir_spectra(partitions: &[Vec<Tap>]) -> Vec<f32> {
    let mut result = Vec::with_capacity(partitions.len() * N);
    for taps in partitions {
        for k in 0..BLOCK {
            let frequency = -(std::f64::consts::TAU / N as f64) * k as f64;
            let mut real = 0.0;
            let mut imaginary = 0.0;
            for &(sample, gain) in taps {
                let (sin, cos) = (frequency * sample as f64).sin_cos();
                real += gain * cos;
                imaginary += gain * sin;
            }
            result.push(real as f32);
            result.push(imaginary as f32);
        }
    }
    result
}

fn input_stream() -> Vec<f32> {
    let mut input = vec![0.0; INPUT_BLOCKS * BLOCK];
    input[0] = 0.5;
    input[BLOCK - 1] = -0.25;
    for (i, sample) in input[BLOCK..2 * BLOCK].iter_mut().enumerate() {
        *sample = if i.is_multiple_of(2) { 0.5 } else { -0.125 };
    }
    let mut seed = 0x6f41_35b2_71a0_8c57_u64;
    for sample in &mut input[2 * BLOCK..(INPUT_BLOCKS - 1) * BLOCK] {
        seed ^= seed << 13;
        seed ^= seed >> 7;
        seed ^= seed << 17;
        *sample = ((seed >> 49) as i32 - 16384) as f32 / 32768.0;
    }
    *input.last_mut().unwrap() = -0.5;
    input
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

fn direct_reference(input: &[f32], taps: &[Vec<Tap>], output_blocks: usize) -> Vec<f64> {
    // Each partition represents a circular 2048-sample convolution of a
    // zero-padded input block. The guest consumes its second half. Delay p
    // selects the input block p places behind the current command.
    let mut output = vec![0.0; output_blocks * BLOCK];
    for (input_block, block) in input.chunks_exact(BLOCK).enumerate() {
        for (delay, partition) in taps.iter().enumerate() {
            let output_block = input_block + delay;
            for (source_sample, &source_value) in block.iter().enumerate() {
                for &(offset, gain) in partition {
                    let sample = (source_sample + offset) % N;
                    if sample >= BLOCK {
                        output[output_block * BLOCK + sample - BLOCK] +=
                            f64::from(source_value) * gain;
                    }
                }
            }
        }
    }
    for (block_number, block) in output.chunks_exact_mut(BLOCK).enumerate() {
        let [start, end] = gains(block_number).map(f64::from);
        for (index, sample) in block.iter_mut().enumerate() {
            // CHAD's inverse scales by 2/N rather than the standard 1/N
            // for a conjugate-symmetric spectrum (IFFT_SCALE in dsp/fft.rs).
            *sample *= 2.0 * (start + (end - start) * index as f64 / BLOCK as f64);
        }
    }
    output
}

fn process_stream(ir: &[f32], input: &[f32], output_blocks: usize) -> Vec<f32> {
    let mut dsp_memory = vec![0u8; 0x1_0000];
    let mut dsp = std::ptr::null_mut();
    assert_eq!(
        XDspConnectWithMaximumStreamLimit(
            dsp_memory.as_mut_ptr().cast(),
            dsp_memory.len() as u32,
            4,
            2,
            1,
            &mut dsp,
        ),
        S_OK,
    );
    let mut status_ptr = std::ptr::null();
    let mut stream = std::ptr::null_mut();
    let desc = test_desc(CONVOLUTION, BLOCK as u32, 1, ir);
    assert_eq!(XDspActivate(dsp, &desc, &mut status_ptr, &mut stream), S_OK);
    // SAFETY: this test owns the connection and the stream returned by XDspActivate.
    assert!(unsafe { (*stream).convolution.is_some() });

    let silence = [0.0f32; BLOCK];
    let mut output = Vec::with_capacity(output_blocks * BLOCK);
    let mut output_block = [0.0f32; BLOCK + 1];
    for block in 0..output_blocks {
        let source = if block < INPUT_BLOCKS {
            &input[block * BLOCK..(block + 1) * BLOCK]
        } else {
            &silence
        };
        output_block[BLOCK] = f32::INFINITY;
        let command = Command {
            gains: gains(block),
            input: source.as_ptr(),
            output: output_block.as_mut_ptr(),
            reserved: 0,
        };
        let mut ticket = 0;
        assert_eq!(XDspSubmitCommand(stream, &command, &mut ticket), S_OK);
        assert_eq!(ticket, block as u32 + 1);
        // SAFETY: XDspActivate returned a live status block. Only this thread submits commands.
        let status = unsafe { &*status_ptr };
        assert_eq!(
            (status.submitted, status.completed, status.result),
            (ticket, ticket, S_OK)
        );
        assert_eq!(output_block[BLOCK], f32::INFINITY);
        output.extend_from_slice(&output_block[..BLOCK]);
    }
    assert_eq!(XDspDeactivate(stream), S_OK);
    assert_eq!(XDspDisconnect(dsp), S_OK);
    output
}

#[test]
fn valid_dsp_stream_matches_direct_f64_reference() {
    let (avx2, fma) = (
        std::is_x86_feature_detected!("avx2"),
        std::is_x86_feature_detected!("fma"),
    );
    println!("DSP CPU avx2={avx2} fma={fma}");
    let input = input_stream();
    for count in [1, 13, 64] {
        let partitions: Vec<_> = (0..count).map(signed_pairs).collect();
        let ir = ir_spectra(&partitions);
        let blocks = INPUT_BLOCKS + count + 2;
        let reference = direct_reference(&input, &partitions, blocks);
        let output = process_stream(&ir, &input, blocks);
        let mut peak = 0.0f64;
        let mut max_error = 0.0f64;
        let mut squared = 0.0f64;
        for (&got, &want) in output.iter().zip(&reference) {
            assert!(got.is_finite());
            let error = (f64::from(got) - want).abs();
            peak = peak.max(want.abs());
            max_error = max_error.max(error);
            squared += error * error;
        }
        assert!(peak > 0.0 && max_error / peak < 1e-4, "partitions={count}, peak={peak}, max_error={max_error}");
        let tail = (INPUT_BLOCKS + count - 1) * BLOCK;
        assert!(output[tail..].iter().all(|&value| value == 0.0));
        let rms = (squared / output.len() as f64).sqrt();
        println!(
            "DSP_STREAM partitions={count} blocks={blocks} samples={} peak={peak:.9e} max={max_error:.9e} rms={rms:.9e}",
            output.len(),
        );
        if let Some(directory) = std::env::var_os("DSP_STREAM_CAPTURE") {
            let path = std::path::Path::new(&directory).join(format!("{count}.f32le"));
            let out: Vec<u8> = output.into_iter().flat_map(f32::to_le_bytes).collect();
            std::fs::write(path, out).unwrap();
        }
    }
}
