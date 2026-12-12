
    fn refresh_report_samples(label: &str, samples: &[f32]) {
        let negative = samples.iter().filter(|&&value| value < 0.0).count();
        let positive = samples.iter().filter(|&&value| value > 0.0).count();
        let zero = samples.iter().filter(|&&value| value == 0.0).count();
        let min = samples.iter().copied().reduce(f32::min).expect("nonempty sample slice");
        let max = samples.iter().copied().reduce(f32::max).expect("nonempty sample slice");
        assert_eq!(negative + positive + zero, samples.len());
        println!("SIGN\t{label}\t{}\t{negative}\t{zero}\t{positive}\t{min:.9}\t{max:.9}",
                 samples.len());
    }

    #[test]
    fn refresh_random_input_distribution() {
        println!();
        let make_stream = |shift: u32, amplitude: f32| {
            let mut seed = 0x9e37_79b9_7f4a_7c15u64;
            std::iter::from_fn(move || {
                seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
                Some(((seed >> shift) as i32) as f32 / i32::MAX as f32 * amplitude)
            })
        };

        let n_window_draws = 2 * (16 + 22 + 128 + 256 + 512);
        let n_pcm_draws = 2 * (8 + 16 + 23 + FRAME_SAMPLES);
        let samples: Vec<_> = make_stream(PARITY_SHIFT, 1.25)
            .take(n_window_draws + n_pcm_draws).collect();
        refresh_report_samples("parity-window-and-coefficients", &samples[..n_window_draws]);
        refresh_report_samples("parity-pcm-before-edge-overrides", &samples[n_window_draws..]);
        let benchmark: Vec<_> = make_stream(BENCH_SHIFT, 0.9).take(2 * FRAME_SAMPLES).collect();
        refresh_report_samples("benchmark-draws", &benchmark);
        let mut after = benchmark.clone();
        for block in after.chunks_exact_mut(FRAME_SAMPLES) {
            window_overlap(block, &windows()[2]);
        }
        refresh_report_samples("benchmark-after-overlap", &after);
        assert_eq!(benchmark.iter().any(|&v| v < 0.0), BENCH_SHIFT == 32);
        assert_eq!(samples.iter().any(|&v| v < 0.0), PARITY_SHIFT == 32);
    }
