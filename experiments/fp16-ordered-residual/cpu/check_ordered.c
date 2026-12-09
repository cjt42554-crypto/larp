/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Binary16 triples in, FastTwoSum intermediates and RNE/RTZ comparisons out. */
#include <stdint.h>
#include <stdio.h>

#include "softfloat.h"

static float32_t magnitude(float32_t x) {
    x.v &= UINT32_C(0x7fffffff);
    return x;
}

static float32_t round_to_odd(float32_t sum, float32_t error) {
    const float32_t zero = {0};
    if (f32_lt_quiet(zero, magnitude(error))) {
        const uint32_t toward_zero = (sum.v ^ error.v) >> 31;
        sum.v = (sum.v - toward_zero) | UINT32_C(1);
    }
    return sum;
}

static float32_t round_to_odd_by_comparison(float32_t sum, float32_t lo, float32_t recovered) {
    const int negative_error = f32_lt_quiet(lo, recovered);
    const int positive_error = f32_lt_quiet(recovered, lo);
    if (negative_error || positive_error) {
        const uint32_t toward_zero = (sum.v >> 31) ^ (uint32_t)negative_error;
        sum.v = (sum.v - toward_zero) | UINT32_C(1);
    }
    return sum;
}

int main(void) {
    float16_t inputs[3];
    while (fread(inputs, sizeof(inputs), 1, stdin) == 1) {
        softfloat_roundingMode = softfloat_round_near_even;
        const float32_t a = f16_to_f32(inputs[0]);
        const float32_t b = f16_to_f32(inputs[1]);
        const float32_t addend = f16_to_f32(inputs[2]);
        const float32_t product = f32_mul(a, b);
        const float32_t sum = f32_mulAdd(a, b, addend);
        const float32_t plain_sum = f32_add(product, addend);
        const int addend_first = f32_lt_quiet(magnitude(product), magnitude(addend));
        const float32_t hi = addend_first ? addend : product;
        const float32_t lo = addend_first ? product : addend;
        const float32_t low_part = f32_sub(sum, hi);
        const float32_t error = f32_sub(lo, low_part);
        const float32_t odd = round_to_odd(sum, error);
        const float32_t compared = round_to_odd_by_comparison(sum, lo, low_part);
        if (compared.v != odd.v) {
            fprintf(stderr, "comparison-only residual differs for %04x %04x %04x\n",
                    (unsigned)inputs[0].v, (unsigned)inputs[1].v, (unsigned)inputs[2].v);
            return 1;
        }
        const uint32_t intermediates[] = {product.v, sum.v, plain_sum.v, hi.v, lo.v, low_part.v, error.v, odd.v};
        const uint_fast8_t modes[] = {softfloat_round_near_even, softfloat_round_minMag};
        uint16_t output[4];
        for (unsigned i = 0; i < 2; ++i) {
            softfloat_roundingMode = modes[i];
            output[2 * i] = f16_mulAdd(inputs[0], inputs[1], inputs[2]).v;
            output[2 * i + 1] = f32_to_f16(odd).v;
        }
        if (fwrite(intermediates, sizeof(intermediates), 1, stdout) != 1 ||
                fwrite(output, sizeof(output), 1, stdout) != 1) {
            return 1;
        }
    }
    return ferror(stdin) || fflush(stdout) == EOF;
}
