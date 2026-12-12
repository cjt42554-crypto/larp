mod preserve {
#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2")]
#[inline]
unsafe fn pcm_to_i32_avx2(v: std::arch::x86_64::__m256) -> std::arch::x86_64::__m256i {
    use std::arch::x86_64::{
        _CMP_ORD_Q, _mm256_add_ps, _mm256_and_ps, _mm256_cmp_ps, _mm256_cvttps_epi32,
        _mm256_max_ps, _mm256_min_ps, _mm256_mul_ps, _mm256_or_ps, _mm256_set1_ps,
    };
    let scale = _mm256_set1_ps(32768.0);
    let lo_bound = _mm256_set1_ps(-32768.0);
    let hi_bound = _mm256_set1_ps(32767.0);
    let sign_mask = _mm256_set1_ps(-0.0);
    // Largest f32 strictly below 0.5: `trunc(c + copysign(0x3effffff, c))` matches
    // `f32::round` (ties away from zero) for every finite `c` in `[-32768.0, 32767.0]`.
    let half_down = _mm256_set1_ps(f32::from_bits(0x3eff_ffff));
    let scaled = _mm256_mul_ps(v, scale);
    let clamped = _mm256_max_ps(_mm256_min_ps(scaled, hi_bound), lo_bound);
    let rounded = _mm256_add_ps(clamped, _mm256_or_ps(_mm256_and_ps(clamped, sign_mask), half_down));
    let non_nan = _mm256_cmp_ps::<_CMP_ORD_Q>(v, v);
    _mm256_cvttps_epi32(_mm256_and_ps(rounded, non_nan))
}

    #[target_feature(enable = "avx2")]
    #[inline]
    pub(super) unsafe fn apply(v: std::arch::x86_64::__m256) -> std::arch::x86_64::__m256i {
        // SAFETY: the caller has established AVX2 support.
        unsafe { pcm_to_i32_avx2(v) }
    }
}
mod count_halves {
#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2")]
#[inline]
unsafe fn pcm_to_i32_avx2(v: std::arch::x86_64::__m256) -> std::arch::x86_64::__m256i {
    use std::arch::x86_64::*;
    let ordered = _mm256_cmp_ps::<_CMP_ORD_Q>(v, v);
    let finite = _mm256_min_ps(
        _mm256_max_ps(_mm256_and_ps(v, ordered), _mm256_set1_ps(-1.0)),
        _mm256_set1_ps(1.0),
    );
    let halves = _mm256_cvttps_epi32(_mm256_mul_ps(finite, _mm256_set1_ps(65536.0)));
    // Negative odd counts already round away under an arithmetic shift.
    // Add one to nonnegative counts so odd positive counts round up too.
    let add = _mm256_cmpgt_epi32(halves, _mm256_set1_epi32(-1));
    _mm256_srai_epi32::<1>(_mm256_sub_epi32(halves, add))
}

    #[target_feature(enable = "avx2")]
    #[inline]
    pub(super) unsafe fn apply(v: std::arch::x86_64::__m256) -> std::arch::x86_64::__m256i {
        // SAFETY: the caller has established AVX2 support.
        unsafe { pcm_to_i32_avx2(v) }
    }
}
mod parallel_sign {
#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2")]
#[inline]
unsafe fn pcm_to_i32_avx2(v: std::arch::x86_64::__m256) -> std::arch::x86_64::__m256i {
    use std::arch::x86_64::*;
    let ordered = _mm256_cmp_ps::<_CMP_ORD_Q>(v, v);
    let finite = _mm256_min_ps(
        _mm256_max_ps(_mm256_and_ps(v, ordered), _mm256_set1_ps(-1.0)),
        _mm256_set1_ps(1.0),
    );
    let halves = _mm256_cvttps_epi32(_mm256_mul_ps(finite, _mm256_set1_ps(65536.0)));
    // Negative odd counts already round away under an arithmetic shift.
    // Add one to nonnegative counts so odd positive counts round up too.
    let add = _mm256_castps_si256(_mm256_cmp_ps::<_CMP_GE_OQ>(v, _mm256_setzero_ps()));
    _mm256_srai_epi32::<1>(_mm256_sub_epi32(halves, add))
}

    #[target_feature(enable = "avx2")]
    #[inline]
    pub(super) unsafe fn apply(v: std::arch::x86_64::__m256) -> std::arch::x86_64::__m256i {
        // SAFETY: the caller has established AVX2 support.
        unsafe { pcm_to_i32_avx2(v) }
    }
}
mod mutant_half {
#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2")]
#[inline]
unsafe fn pcm_to_i32_avx2(v: std::arch::x86_64::__m256) -> std::arch::x86_64::__m256i {
    use std::arch::x86_64::{
        _CMP_ORD_Q, _mm256_add_ps, _mm256_and_ps, _mm256_cmp_ps, _mm256_cvttps_epi32,
        _mm256_max_ps, _mm256_min_ps, _mm256_mul_ps, _mm256_or_ps, _mm256_set1_ps,
    };
    let scale = _mm256_set1_ps(32768.0);
    let lo_bound = _mm256_set1_ps(-32768.0);
    let hi_bound = _mm256_set1_ps(32767.0);
    let sign_mask = _mm256_set1_ps(-0.0);
    // Largest f32 strictly below 0.5: `trunc(c + copysign(0x3effffff, c))` matches
    // `f32::round` (ties away from zero) for every finite `c` in `[-32768.0, 32767.0]`.
    let half_down = _mm256_set1_ps(0.5);
    let scaled = _mm256_mul_ps(v, scale);
    let clamped = _mm256_max_ps(_mm256_min_ps(scaled, hi_bound), lo_bound);
    let rounded = _mm256_add_ps(clamped, _mm256_or_ps(_mm256_and_ps(clamped, sign_mask), half_down));
    let non_nan = _mm256_cmp_ps::<_CMP_ORD_Q>(v, v);
    _mm256_cvttps_epi32(_mm256_and_ps(rounded, non_nan))
}

    #[target_feature(enable = "avx2")]
    #[inline]
    pub(super) unsafe fn apply(v: std::arch::x86_64::__m256) -> std::arch::x86_64::__m256i {
        // SAFETY: the caller has established AVX2 support.
        unsafe { pcm_to_i32_avx2(v) }
    }
}
mod mutant_nan {
#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2")]
#[inline]
unsafe fn pcm_to_i32_avx2(v: std::arch::x86_64::__m256) -> std::arch::x86_64::__m256i {
    use std::arch::x86_64::*;
    let finite = _mm256_min_ps(
        _mm256_max_ps(v, _mm256_set1_ps(-1.0)),
        _mm256_set1_ps(1.0),
    );
    let halves = _mm256_cvttps_epi32(_mm256_mul_ps(finite, _mm256_set1_ps(65536.0)));
    // Negative odd counts already round away under an arithmetic shift.
    // Add one to nonnegative counts so odd positive counts round up too.
    let add = _mm256_cmpgt_epi32(halves, _mm256_set1_epi32(-1));
    _mm256_srai_epi32::<1>(_mm256_sub_epi32(halves, add))
}

    #[target_feature(enable = "avx2")]
    #[inline]
    pub(super) unsafe fn apply(v: std::arch::x86_64::__m256) -> std::arch::x86_64::__m256i {
        // SAFETY: the caller has established AVX2 support.
        unsafe { pcm_to_i32_avx2(v) }
    }
}
