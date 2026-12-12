from pathlib import Path
from hashlib import sha256
import sys


source = Path(sys.argv[1])
output = Path(sys.argv[2])
arms = ('4649-preserve-pcm', 'count-halves', 'parallel-sign')
declaration = 'unsafe fn pcm_to_i32_avx2('
wrapper = '''
    #[target_feature(enable = "avx2")]
    #[inline]
    pub(super) unsafe fn apply(v: std::arch::x86_64::__m256) -> std::arch::x86_64::__m256i {
        // SAFETY: the caller has established AVX2 support.
        unsafe { pcm_to_i32_avx2(v) }
    }
'''


def module(name, body):
    return f'mod {name} {{\n{body}{wrapper}}}\n'


print('arm	source_sha256	extracted_sha256')
generated = []
bodies = []
for name in arms:
    blob = (source / (name + '.rs')).read_bytes()
    lines = blob.decode().splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.startswith(declaration)]
    if len(starts) != 1:
        raise ValueError(f'{name}: expected one PCM conversion function')
    start, = starts
    end = next(i for i in range(start, len(lines)) if lines[i] == '}\n') + 1
    while start and lines[start - 1].startswith('#['):
        start -= 1
    function = ''.join(lines[start:end])
    print(name, sha256(blob).hexdigest(), sha256(function.encode()).hexdigest(), sep='\t')
    bodies.append(function)

for name, body in zip(('preserve', 'count_halves', 'parallel_sign'), bodies):
    generated.append(module(name, body))

assert bodies[0].count('f32::from_bits(0x3eff_ffff)') == 1
generated.append(module('mutant_half', bodies[0].replace('f32::from_bits(0x3eff_ffff)', '0.5')))
assert bodies[1].count('_mm256_and_ps(v, ordered)') == 1
assert bodies[1].count('    let ordered = _mm256_cmp_ps::<_CMP_ORD_Q>(v, v);\n') == 1
no_nan = bodies[1].replace('_mm256_and_ps(v, ordered)', 'v').replace('    let ordered = _mm256_cmp_ps::<_CMP_ORD_Q>(v, v);\n', '')
generated.append(module('mutant_nan', no_nan))
output.write_text(''.join(generated))
