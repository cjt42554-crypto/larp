/* SPDX-License-Identifier: GPL-3.0-or-later */
#include <stdint.h>
#include <stdio.h>

#include "softfloat.h"

static float32_t oddify(float32_t sum, float32_t error) {
    const uint32_t magnitude = error.v & UINT32_C(0x7fffffff);
    if (magnitude != 0 && magnitude <= UINT32_C(0x7f800000)) {
        /* Select the adjacent odd f32 in the direction of the exact sum. */
        sum.v = (sum.v - ((sum.v ^ error.v) >> 31)) | UINT32_C(1);
    }
    return sum;
}

int main(void) {
    float16_t inputs[3];
    while (fread(inputs, sizeof(inputs), 1, stdin) == 1) {
        const float16_t a = inputs[0], b = inputs[1], c = inputs[2];
        softfloat_roundingMode = softfloat_round_near_even;
        const float32_t a32 = f16_to_f32(a), b32 = f16_to_f32(b), c32 = f16_to_f32(c);
        const float32_t p = f32_mul(a32, b32);
        const float32_t baseline = f32_mulAdd(a32, b32, c32);
        const float32_t s = f32_add(p, c32);
        const float32_t back_c = f32_sub(s, p);
        const float32_t back_p = f32_sub(s, c32);
        const float32_t error_c = f32_sub(c32, back_c);
        const float32_t standard_error = f32_add(f32_sub(p, f32_sub(s, back_c)), error_c);
        const float32_t parallel_error = f32_add(f32_sub(p, back_p), error_c);
        const float32_t standard = oddify(s, standard_error);
        const float32_t parallel = oddify(s, parallel_error);

        const uint_fast8_t modes[] = {softfloat_round_near_even, softfloat_round_minMag};
        uint16_t results[8];
        for (size_t i = 0; i < sizeof(modes) / sizeof(*modes); i++) {
            softfloat_roundingMode = modes[i];
            results[i * 4] = f16_mulAdd(a, b, c).v;
            results[i * 4 + 1] = f32_to_f16(baseline).v;
            results[i * 4 + 2] = f32_to_f16(standard).v;
            results[i * 4 + 3] = f32_to_f16(parallel).v;
        }
        if (fwrite(results, sizeof(results), 1, stdout) != 1) {
            return 1;
        }
    }
    return ferror(stdin) || fflush(stdout) == EOF;
}
