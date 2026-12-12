use std::arch::{asm, x86_64::*};
use std::time::Instant;

include!(concat!(env!("XMA_GENERATED"), "/arms.rs"));

const SHAPE: [i16; 16] = [0, 1, 2, 3, 0, 1, 2, 3, 4, 5, 6, 7, 4, 5, 6, 7];

// Exact encoding of (2n+1) / 65536. The numerator has at most 17 bits.
fn boundary(n: u32) -> u32 {
    let numerator = 2 * n + 1;
    let highest = numerator.ilog2();
    ((111 + highest) << 23) | ((numerator << (23 - highest)) & 0x007f_ffff)
}

#[cold]
#[target_feature(enable = "avx2")]
fn unexpected(test: &str, start: u32, valid: usize, expected: __m256i, actual: __m256i) -> ! {
    let mut expected_words = [0i16; 16];
    let mut actual_words = [0i16; 16];
    // SAFETY: both arrays have 32 writable bytes.
    unsafe {
        _mm256_storeu_si256(expected_words.as_mut_ptr().cast(), expected);
        _mm256_storeu_si256(actual_words.as_mut_ptr().cast(), actual);
    }
    for slot in 0..16 {
        let lane = SHAPE[slot] as usize;
        if lane < valid && expected_words[slot] != actual_words[slot] {
            let sign = if slot & 4 == 0 { 0 } else { 0x8000_0000 };
            let bits = (start + lane as u32) | sign;
            panic!("{test} bits={bits:08x} expected={} actual={}", expected_words[slot], actual_words[slot]);
        }
    }
    panic!("{test} reported a mismatch outside the valid lanes");
}

#[inline]
#[target_feature(enable = "avx2")]
fn check_packet(words: __m256i, start: u32, valid: usize, expected: __m256i, invalid: __m256i) {
    let positive = _mm256_castsi256_ps(words);
    let negative = _mm256_castsi256_ps(_mm256_or_si256(words, _mm256_set1_epi32(i32::MIN)));
    // SAFETY: this function runs only with AVX2. Each arm is extracted as written.
    let (a, b, c) = unsafe {
        (
            _mm256_packs_epi32(preserve::apply(positive), preserve::apply(negative)),
            _mm256_packs_epi32(count_halves::apply(positive), count_halves::apply(negative)),
            _mm256_packs_epi32(parallel_sign::apply(positive), parallel_sign::apply(negative)),
        )
    };
    let ea = _mm256_cmpeq_epi16(a, expected);
    let eb = _mm256_cmpeq_epi16(b, expected);
    let ec = _mm256_cmpeq_epi16(c, expected);
    let same = _mm256_and_si256(ea, _mm256_and_si256(eb, ec));
    if _mm256_movemask_epi8(_mm256_or_si256(same, invalid)) != -1 {
        for (name, got, eq) in [('a', a, ea), ('b', b, eb), ('c', c, ec)] {
            if _mm256_movemask_epi8(_mm256_or_si256(eq, invalid)) != -1 {
                let impl_name = match name {
                    'a' => "4649-preserve-pcm",
                    'b' => "count-halves",
                    _ => "parallel-sign",
                };
                unexpected(impl_name, start, valid, expected, got);
            }
        }
    }
}

#[target_feature(enable = "avx2")]
fn magnitude_range(start: u32, end: u32, pos: i16, neg: i16) -> u64 {
    assert!(start <= end && end <= 0x8000_0000);
    let expected = _mm256_setr_epi16(pos, pos, pos, pos, neg, neg, neg, neg, pos, pos, pos, pos, neg, neg, neg, neg);
    let mut words = _mm256_add_epi32(_mm256_set1_epi32(start as i32), _mm256_setr_epi32(0, 1, 2, 3, 4, 5, 6, 7));
    let step = _mm256_set1_epi32(8);
    let mut next = start;
    while end - next >= 8 {
        check_packet(words, next, 8, expected, _mm256_setzero_si256());
        next += 8;
        words = _mm256_add_epi32(words, step);
    }
    let tail = end - next;
    if tail != 0 {
        // SAFETY: SHAPE contains exactly 16 i16 lane IDs.
        let shape = unsafe { _mm256_loadu_si256(SHAPE.as_ptr().cast()) };
        let invalid = _mm256_cmpgt_epi16(shape, _mm256_set1_epi16((tail - 1) as i16));
        check_packet(words, next, tail as usize, expected, invalid);
        next += tail;
    }
    u64::from(next - start) * 2
}

#[target_feature(enable = "avx2")]
fn mutations() {
    // Each mutant independently fails a known zero interval of the oracle.
    for (name, bits, want) in [
        ("half-bias", boundary(0) - 1, 1),
        ("nan-mask", 0x7fc0_0123, i16::MIN),
    ] {
        let v = _mm256_castsi256_ps(_mm256_set1_epi32(bits as i32));
        // SAFETY: AVX2 is available. The mutants are only used on these probes.
        let mixed = unsafe {
            if name == "half-bias" { mutant_half::apply(v) } else { mutant_nan::apply(v) }
        };
        let packed = _mm256_packs_epi32(mixed, mixed);
        let lane = _mm256_extract_epi16::<0>(packed) as i16;
        assert_eq!(lane, want);
        assert_ne!(lane, 0);
        println!("mutation={name} bits={bits:08x} expected=0 actual={lane} caught=yes");
    }
    // Force all seven tail lengths. The invalid lanes extend past an actual
    // half boundary in the first interval, so they must be masked.
    for tail in 1..=7 {
        assert_eq!(magnitude_range(boundary(0) - tail, boundary(0), 0, 0), u64::from(2 * tail));
        assert_eq!(magnitude_range(0x7f80_0001, 0x7f80_0001 + tail, 0, 0), u64::from(2 * tail));
    }
    println!("tail_lengths=1,2,3,4,5,6,7 checked=yes");
}

#[target_feature(enable = "avx2")]
fn sweep(probe: bool) -> u64 {
    let mut visited = 0u64;
    let mut start = 0u32;
    let mut run = |start: u32, end: u32, pos, neg| {
        if !probe || end - start <= 128 {
            visited += magnitude_range(start, end, pos, neg);
        } else if start == 0 {
            visited += magnitude_range(start, start + (1 << 25), pos, neg);
            visited += magnitude_range(end - 32, end, pos, neg);
        } else {
            visited += magnitude_range(start, start + 32, pos, neg);
            visited += magnitude_range(end - 32, end, pos, neg);
        }
    };
    for n in 0..=32768u32 {
        let end = boundary(n);
        let pos = n.min(32767) as i16;
        let neg = -(n as i32).min(32768) as i16;
        run(start, end, pos, neg);
        start = end;
    }
    run(start, 0x7f80_0001, i16::MAX, i16::MIN); // Remaining finite values and infinity.
    run(0x7f80_0001, 0x8000_0000, 0, 0); // Every nonzero NaN payload, both signs.
    visited
}

fn main() {
    assert!(is_x86_feature_detected!("avx2"), "AVX2 is required");
    let mut mxcsr = 0u32;
    // SAFETY: STMXCSR writes one word to initialized writable storage.
    unsafe { asm!("stmxcsr [{word}]", word = in(reg) &mut mxcsr, options(nostack)) };
    assert_eq!(mxcsr & !0x3f, 0x1f80, "requires the default MXCSR controls");
    let mode = std::env::args().nth(1).unwrap_or_default();
    assert!(mode == "probe" || mode == "full", "usage: exhaustive probe|full");
    let started = Instant::now();
    // SAFETY: AVX2 was checked above.
    let checked = unsafe {
        mutations();
        sweep(mode == "probe")
    };
    let elapsed = started.elapsed().as_secs_f64();
    if mode == "full" {
        assert_eq!(checked, 1u64 << 32);
    }
    println!("mode={mode} checked_per_arm={checked} matching_arms=3 elapsed_seconds={elapsed:.6} estimated_full_seconds={:.3}",
        elapsed * ((1u64 << 32) as f64) / checked as f64);
}
