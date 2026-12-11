# Direct scaling for the ordinary subnormal RTZ path

Every positive subnormal binary16 magnitude is an integer multiple of `2^-24`. For a binary32 input whose absolute magnitude is below `2^-14`, multiplying by `2^24` and converting the result to an unsigned integer gives its binary16 magnitude rounded toward zero. Normal float inputs scale exactly. A flushed binary32 subnormal contributes zero either way, because its magnitude is already below one binary16 unit. The ordinary integer logic then restores the sign and produces the existing normal, infinity, finite overflow and NaN encodings.

The shader computes this candidate value before selecting the normal, subnormal or exceptional result. Taking an unsigned minimum of the input's magnitude bits and the bit encoding of `2^-14` first makes the subsequent `fptoui` input finite and in `[0, 1024]` on every lane. This also covers infinity and every NaN bit pattern. The scale path uses no native f32-to-f16 conversion. The existing nearest-even path emits byte-identical DXIL in the measured fixture. [Candidate for main](https://github.com/cjt42554-crypto/larp/commit/05ad3781bf89b01dd9a67dd7dd721cd2210b6bb4) · [Shader sizes and identity](shaders.tsv)

The CPU reference constructs each finite half value from its exponent and significand. Consecutive exact binary32 representations partition the input space into half-open magnitude intervals. It checks both signs of every word, with a separate check for all infinities and NaN signs/payloads. On x86 it explicitly clears the FTZ and DAZ bits for one pass and sets both for the other. The observed total was `2^32` checked patterns with zero mismatches in each pass. [Exhaustive source](exhaustive.cpp) · [Recorded result](oracle.tsv)

Both physical GPUs ran the same production-emitter packed and scalar MODE=RTZ programs and the scalar MODE=RNE control used for the checked-native experiment. The switch was unset. The scaled and ordinary results matched byte-for-byte for all 268 inputs per path. The test binaries on upstream `8adda8896086bbfab4c4fc7c9906930c98c87110` also ran the extended in-tree RTZ test on each adapter. The full library reproduced the same five baseline failures on Radeon and the same one on NVIDIA. All other tests had the same outcome. A Windows GNU workspace check with diagnostics enabled and a release build of the application passed. The built executable printed its normal command help under Wine. [Radeon readback](radeon-readback.tsv) · [NVIDIA readback](nvidia-readback.tsv) · [Current-main suite results](current-main-tests.tsv)

The main commit changes the existing translator's `lower.rs`, which participates in the global shader-cache build identity. Adopting it would invalidate existing translation caches on first use. The timing experiment used warm shaders. [Cache build key](https://github.com/larpcity/larp/blob/8adda8896086bbfab4c4fc7c9906930c98c87110/crates/larp-gpu/src/shader_cache.rs)

## Reproduce

```sh
g++ -std=c++20 -O3 -march=native -Wall -Wextra -Werror exhaustive.cpp -o exhaustive
./exhaustive default
./exhaustive flush
```

For the current-main tests, start from `8adda8896086bbfab4c4fc7c9906930c98c87110`, apply `scaled-main.patch` with `git apply --unidiff-zero`, and run the Windows `larp-shader` library test. The patch includes extra checks at the first subnormal and at the normal/subnormal boundary. For the PR-head experiment, install the [same synthetic fixture](../checked-native/README.md) in a separate copy of `039abdc2`, then run `python3 apply_scaled.py /path/to/fixture-workspace`. Run the regular fallback with `LARP_F16_RTZ_NATIVE` unset. [Boundary patch](scaled-main.patch) · [Preparation script](apply_scaled.py)
