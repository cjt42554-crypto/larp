/* SPDX-License-Identifier: GPL-3.0-or-later */
#include <stdint.h>
#include <stdio.h>

#include "softfloat.h"

static float16_t flush(float16_t x) {
    if ((x.v & 0x7fff) < 0x0400) {
        x.v &= 0x8000;
    }
    return x;
}

int main(void) {
    softfloat_roundingMode = softfloat_round_near_even;
    puts("case\ta\tb\tc\tproduct\tfused\tsplit\tf32_then_f16\tfused_input_flush\tfused_output_flush"
         "\tfused_both_flush\tsplit_both_flush");
    char line[128];
    unsigned int index = 0;
    while (fgets(line, sizeof(line), stdin)) {
        if (line[0] == '#') {
            continue;
        }
        unsigned int word[5];
        if (sscanf(line, "%x %x %x %x %x", &word[0], &word[1], &word[2], &word[3], &word[4]) != 5 ||
            (word[0] | word[1] | word[2] | word[3] | word[4]) > 0xffff) {
            return 1;
        }
        float16_t a = {(uint16_t)word[0]};
        float16_t b = {(uint16_t)word[1]};
        float16_t c = {(uint16_t)word[2]};
        float16_t product = f16_mul(a, b);
        float16_t fused = f16_mulAdd(a, b, c);
        float16_t split = f16_add(product, c);
        float16_t through_f32 = f32_to_f16(f32_mulAdd(f16_to_f32(a), f16_to_f32(b), f16_to_f32(c)));
        float16_t fused_input = f16_mulAdd(flush(a), flush(b), flush(c));
        float16_t fused_output = flush(fused);
        float16_t fused_both = flush(fused_input);
        float16_t split_both = flush(f16_add(flush(f16_mul(flush(a), flush(b))), flush(c)));
        printf("%u\t%04x\t%04x\t%04x\t%04x\t%04x\t%04x\t%04x\t%04x\t%04x\t%04x\t%04x\n",
               index, (unsigned)a.v, (unsigned)b.v, (unsigned)c.v, (unsigned)product.v,
               (unsigned)fused.v, (unsigned)split.v, (unsigned)through_f32.v, (unsigned)fused_input.v,
               (unsigned)fused_output.v, (unsigned)fused_both.v, (unsigned)split_both.v);
        index++;
    }
    return ferror(stdin) || fflush(stdout) == EOF || index != 3305;
}
