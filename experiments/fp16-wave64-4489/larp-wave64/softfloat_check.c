/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Read little-endian binary16 triples and write RNE/RTZ binary16 pairs. */
#include <stdint.h>
#include <stdio.h>

#include "softfloat.h"

int main(void) {
    float16_t inputs[3];
    while (fread(inputs, sizeof(inputs), 1, stdin) == 1) {
        uint16_t output[2];
        softfloat_roundingMode = softfloat_round_near_even;
        output[0] = f16_mulAdd(inputs[0], inputs[1], inputs[2]).v;
        softfloat_roundingMode = softfloat_round_minMag;
        output[1] = f16_mulAdd(inputs[0], inputs[1], inputs[2]).v;
        if (fwrite(output, sizeof(output), 1, stdout) != 1) {
            return 1;
        }
    }
    return ferror(stdin) || fflush(stdout) == EOF;
}
