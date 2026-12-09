#[cfg(all(test, target_arch="x86_64"))]
#[test]
#[ignore = "exhaustive CPU measurement"]
fn all_binary32_pcm_inputs_match_scalar() {
    use std::arch::x86_64::*;
    assert!(std::is_x86_feature_detected!("avx2"));
    let start = std::time::Instant::now();
    for block in 0_u64..(1_u64 << 29) {
        let first=(block*8) as u32;
        let words: [u32;8]=std::array::from_fn(|i| first+i as u32);
        let words=std::hint::black_box(words);
        let mut got=[0i32;8];
        // The slice holds eight complete lanes and AVX2 was detected above.
        unsafe {
            let v = _mm256_castsi256_ps(_mm256_loadu_si256(words.as_ptr().cast()));
            _mm256_storeu_si256(got.as_mut_ptr().cast(),pcm_to_i32_avx2(v));
        }
        for i in 0..8 {
            let want=to_i16(f32::from_bits(words[i]));
            assert_eq!(got[i], i32::from(want), "0x{:08x}",words[i]);
        }
    }
    println!("4294967296 binary32 encodings matched in {:.2}s",start.elapsed().as_secs_f64());
}
