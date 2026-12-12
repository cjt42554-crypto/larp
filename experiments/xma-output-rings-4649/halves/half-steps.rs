/// Count signed half steps before rounding. The final signed pack saturates
/// +32768 to i16::MAX. Mask NaNs to zero before clamping infinities.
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
