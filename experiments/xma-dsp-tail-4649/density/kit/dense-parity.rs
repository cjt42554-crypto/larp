
#[cfg(all(test, target_arch = "x86_64"))]
mod density_probe {
    use super::*;

    fn fixture(n: usize, mut seed: u64) -> Vec<Spectrum> {
        let mut sample = || {
            seed ^= seed << 13;
            seed ^= seed >> 7;
            seed ^= seed << 17;
            let value = ((seed >> 52) as i32 - 2048) as f32 / 1024.0;
            match seed & 63 {
                0 => -0.0,
                1 => 0.0,
                _ => value,
            }
        };
        let mut data = Vec::with_capacity(n);
        for _ in 0..n {
            let mut spectrum = Spectrum::ZERO;
            for (re, im) in spectrum.re.iter_mut().zip(&mut spectrum.im) {
                *re = sample();
                *im = sample();
            }
            data.push(spectrum);
        }
        data
    }

    #[test]
    fn dense_accumulation_is_bit_exact() {
        assert!(has_avx2_fma(), "dense experiment requires AVX2 and FMA");
        let mut layouts = 0;
        let mut components = 0;
        for n in [1usize, 2, 3, 5, 8, 31, 32, 1023, 1024, 1025] {
            let ring = fixture(n, 0x43f2_5e3c_0768_d921);
            let ir = fixture(n, 0x7a90_21fc_4be6_0785);
            let mut heads: Vec<_> = if n <= 32 {
                (0..n).collect()
            } else {
                vec![0, 1, 2, n / 2 - 1, n / 2, n - 2, n - 1]
            };
            heads.sort_unstable();
            heads.dedup();
            for head in heads {
                let mut expected = Spectrum::ZERO;
                let mut actual = Spectrum::ZERO;
                // SAFETY: AVX2 and FMA were checked; both arrays have n aligned spectra,
                // head < n, the reference slots are reduced modulo n, and None marks a dense IR.
                unsafe {
                    convolve_init_1_avx2_fma(&mut expected, &ring[head], &ir[0]);
                    for (delay, response) in ir.iter().enumerate().skip(1) {
                        let slot = (head + n - delay) % n;
                        convolve_acc_1_avx2_fma(&mut expected, &ring[slot], response);
                    }
                    convolve_partitions_avx2_fma(&mut actual, &ring, &ir, head, None);
                }
                for bin in 0..HALF_BINS {
                    assert_eq!(actual.re[bin].to_bits(), expected.re[bin].to_bits(),
                               "real bin {bin}, partitions {n}, ring head {head}");
                    assert_eq!(actual.im[bin].to_bits(), expected.im[bin].to_bits(),
                               "imaginary bin {bin}, partitions {n}, ring head {head}");
                }
                layouts += 1;
                components += 2 * HALF_BINS;
            }
        }
        println!("dense parity: {layouts} ring layouts, {components} bit-exact components");
    }
}
