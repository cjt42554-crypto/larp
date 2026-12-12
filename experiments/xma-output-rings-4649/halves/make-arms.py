"""Derive two signed half-step quantizers from the #4649 PCM-only transplant."""
from pathlib import Path
import sys
d = Path(sys.argv[1])
ref = (d / "4649-preserve-pcm.rs").read_text()
helper = Path(__file__).with_name("half-steps.rs").read_text().rstrip()+"\n\n"
a = ref.index("/// Converts 8 `f32` PCM")
b = ref.index('#[cfg(target_arch = "x86_64")]\n#[target_feature(enable = "avx2")]\nunsafe fn append_i16_mono_avx2',a)
q = ref[:a] + helper + ref[b:]
(d / "count-halves.rs").write_text(q)
slow = 'let add = _mm256_cmpgt_epi32(halves, _mm256_set1_epi32(-1));'
fast = 'let add = _mm256_castps_si256(_mm256_cmp_ps::<_CMP_GE_OQ>(v, _mm256_setzero_ps()));'
assert q.count(slow)==1
(d / "parallel-sign.rs").write_text(q.replace(slow, fast))
