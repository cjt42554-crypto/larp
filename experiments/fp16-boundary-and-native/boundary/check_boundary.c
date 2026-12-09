/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Read little-endian binary16 triples and emit results for all FMA output scales. */
#include <stdint.h>
#include <stdio.h>

#include "softfloat.h"

static float32_t two_sum_odd(float32_t sum, float32_t product, float32_t addend) {
    const float32_t rhs = f32_sub(sum, product);
    const float32_t lhs = f32_sub(sum, rhs);
    const float32_t residual = f32_add(f32_sub(product, lhs), f32_sub(addend, rhs));
    const float32_t magnitude = {residual.v & UINT32_C(0x7fffffff)};
    const float32_t zero = {0};
    if (f32_lt_quiet(zero, magnitude)) {
        const uint32_t toward_zero = (sum.v ^ residual.v) >> 31;
        sum.v = (sum.v - toward_zero) | UINT32_C(1);
    }
    return sum;
}

static int near_half_boundary(float32_t sum, int scale_exp, int toward_zero) {
    const uint32_t exp_offset = (uint32_t)scale_exp * UINT32_C(0x00800000);
    const uint32_t a = sum.v & UINT32_C(0x7fffffff);
    const uint32_t first = (toward_zero ? UINT32_C(0x33800000) : UINT32_C(0x33000000)) - exp_offset;
    const uint32_t last = (toward_zero ? UINT32_C(0x477fe000) : UINT32_C(0x477ff000)) - exp_offset;
    const uint32_t normal = UINT32_C(0x38800000) - exp_offset;
    const uint32_t residue = !toward_zero && a >= normal ? UINT32_C(0x1000) : 0;
    /* An unsigned range test rejects zero, NaN, infinity and out-of-range finite values. */
    return a - first <= last - first && (sum.v & UINT32_C(0x1fff)) == residue;
}

static float32_t saturate(float32_t x) {
    const uint32_t magnitude = x.v & UINT32_C(0x7fffffff);
    if ((x.v >> 31) || magnitude > UINT32_C(0x7f800000))
        return (float32_t){0};
    if (magnitude >= UINT32_C(0x3f800000))
        return (float32_t){UINT32_C(0x3f800000)};
    return x;
}

int main(void) {
    const uint_fast8_t modes[] = {softfloat_round_near_even, softfloat_round_minMag};
    const int exponents[] = {0, 1, 2, -1};
    float16_t inputs[3];
    while (fread(inputs, sizeof(inputs), 1, stdin) == 1) {
        softfloat_roundingMode = softfloat_round_near_even;
        const float32_t a = f16_to_f32(inputs[0]);
        const float32_t b = f16_to_f32(inputs[1]);
        const float32_t addend = f16_to_f32(inputs[2]);
        const float32_t product = f32_mul(a, b);
        const float32_t sum = f32_mulAdd(a, b, addend);
        const float32_t plain_sum = f32_add(product, addend);
        const float32_t corrected = two_sum_odd(sum, product, addend);
        // Independent fused half results for the two unmodified rounding modes.
        uint16_t reference[2];
        for (unsigned mode = 0; mode < 2; ++mode) {
            softfloat_roundingMode = modes[mode];
            reference[mode] = f16_mulAdd(inputs[0], inputs[1], inputs[2]).v;
        }
        const uint32_t raw[] = {sum.v, plain_sum.v, corrected.v};
        uint16_t results[2][4][7];
        for (unsigned mode = 0; mode < 2; ++mode) {
            for (unsigned scale = 0; scale < 4; ++scale) {
                softfloat_roundingMode = softfloat_round_near_even;
                const int exponent = exponents[scale];
                const float32_t factor = {(uint32_t)(127 + exponent) << 23};
                const float32_t raw_scaled = scale ? f32_mul(sum, factor) : sum;
                const float32_t fix_scaled = scale ? f32_mul(corrected, factor) : corrected;
                const int gate = near_half_boundary(sum, exponent, (int)mode);
                const float32_t chosen = gate ? fix_scaled : raw_scaled;
                softfloat_roundingMode = modes[mode];
                uint16_t *row = results[mode][scale];
                row[0] = (uint16_t)gate;
                row[1] = f32_to_f16(chosen).v;
                row[2] = f32_to_f16(fix_scaled).v;
                row[3] = f32_to_f16(raw_scaled).v;
                row[4] = f32_to_f16(saturate(chosen)).v;
                row[5] = f32_to_f16(saturate(fix_scaled)).v;
                row[6] = f32_to_f16(saturate(raw_scaled)).v;
            }
        }
        if (fwrite(raw, sizeof(raw), 1, stdout) != 1
                || fwrite(reference, sizeof(reference), 1, stdout) != 1
                || fwrite(results, sizeof(results), 1, stdout) != 1)
            return 1;
    }
    return ferror(stdin) || fflush(stdout) == EOF;
}
