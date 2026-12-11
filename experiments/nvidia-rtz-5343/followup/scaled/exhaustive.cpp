// SPDX-License-Identifier: GPL-3.0-or-later
// Compare both signs of every binary32 word against exact binary16 intervals.
#include <algorithm>
#include <bit>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <string_view>
#if defined(__SSE__)
#include <xmmintrin.h>
#endif

static_assert(sizeof(float) == sizeof(uint32_t) && std::numeric_limits<float>::is_iec559);

uint32_t scaled_rtz(uint32_t bits) {
    const uint32_t a = bits & 0x7fff'ffffu;
    const uint32_t sign = (bits >> 16) & 0x8000u;
    const float capped = std::bit_cast<float>(std::min(a, 0x3880'0000u));
    const uint32_t denormal = static_cast<uint32_t>(capped * 0x1p24f);
    const uint32_t normal = std::min((a - 0x3800'0000u) >> 13, 0x7bffu);
    const uint32_t finite = a < 0x3880'0000u ? denormal : normal;
    const uint32_t nan = 0x7e00u | ((a >> 13) & 0x3ffu);
    return sign | (a > 0x7f80'0000u ? nan : a == 0x7f80'0000u ? 0x7c00u : finite);
}

uint32_t binary32_for_finite_half(uint32_t half) {
    const auto exponent = static_cast<int>(half >> 10);
    const auto fraction = static_cast<int>(half & 1023u);
    const float value = exponent == 0 ? std::ldexp(static_cast<float>(fraction), -24)
                                     : std::ldexp(static_cast<float>(1024 + fraction), exponent - 25);
    return std::bit_cast<uint32_t>(value);
}

int main(int argc, char** argv) {
    if (argc != 2 || (std::string_view(argv[1]) != "default" && std::string_view(argv[1]) != "flush")) {
        return EXIT_FAILURE;
    }
    const bool flush = std::string_view(argv[1]) == "flush";
#if defined(__SSE__)
    constexpr unsigned flush_mask = (1u << 15) | (1u << 6);
    const unsigned before = _mm_getcsr();
    _mm_setcsr(flush ? before | flush_mask : before & ~flush_mask);
    if ((_mm_getcsr() & flush_mask) != (flush ? flush_mask : 0u)) return EXIT_FAILURE;
#else
    if (flush) {
        std::cerr << "flush control requires an SSE floating-point environment\n";
        return EXIT_FAILURE;
    }
#endif
    uint64_t wrong = 0;
    uint64_t tested = 0;
    for (uint32_t half = 0; half < 0x7c00u; ++half) {
        const auto low = binary32_for_finite_half(half);
        const auto high = half == 0x7bffu ? 0x7f80'0000u : binary32_for_finite_half(half + 1);
        for (uint32_t word = low; word < high; ++word) {
            wrong += scaled_rtz(word) != half;
            wrong += scaled_rtz(word | 0x8000'0000u) != (half | 0x8000u);
        }
        tested += 2ull * (high - low);
    }
    for (uint32_t word = 0x7f80'0000u; word < 0x8000'0000u; ++word) {
        const uint32_t fraction = word & 0x7f'ffffu;
        const uint32_t expected = fraction ? 0x7e00u | (fraction >> 13) : 0x7c00u;
        wrong += scaled_rtz(word) != expected;
        wrong += scaled_rtz(word | 0x8000'0000u) != (expected | 0x8000u);
        tested += 2;
    }
    std::cout << argv[1] << '\t' << tested << '\t' << wrong << '\n';
    return tested == (1ull << 32) && wrong == 0 ? EXIT_SUCCESS : EXIT_FAILURE;
}
