/* Independently check the fused result and tininess-after-rounding in SoftFloat. */
#include <stdint.h>
#include <stdio.h>

#include "softfloat.h"

int main(void) {
    uint16_t in[3];
    softfloat_detectTininess = softfloat_tininess_afterRounding;
    const uint_fast8_t rounding[] = {softfloat_round_near_even, softfloat_round_minMag};
    while (fread(in, sizeof(in), 1, stdin) == 1) {
        uint16_t result[4];
        for (size_t i = 0; i < 2; ++i) {
            softfloat_exceptionFlags = 0;
            softfloat_roundingMode = rounding[i];
            const float16_t rounded = f16_mulAdd((float16_t){in[0]}, (float16_t){in[1]}, (float16_t){in[2]});
            result[i * 2] = rounded.v;
            result[i * 2 + 1] = (softfloat_exceptionFlags & softfloat_flag_underflow) != 0;
        }
        if (fwrite(result, sizeof(result), 1, stdout) != 1) {
            return 1;
        }
    }
    return ferror(stdin) || fflush(stdout) == EOF;
}
