// SPDX-License-Identifier: GPL-3.0-or-later
// Check the checked-native conversion against an independent binary16 table.
#include <algorithm>
#include <array>
#include <bit>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <set>
#include <string_view>

using U32 = std::uint32_t;
using U64 = std::uint64_t;
constexpr U32 max_half = 0x7bff;
constexpr U32 half_inf = 0x7c00;
constexpr U32 float_inf = 0x7f800000;
constexpr U32 sign_mask = 0x80000000;
constexpr U32 float_fraction_mask = (1u << 23) - 1;

// Exact positive float encoding of a small integer times a power of two.
static U32 encode_float(U64 integer, int exponent) {
    if (integer == 0) return 0;
    const int top = static_cast<int>(std::bit_width(integer)) - 1;
    const U64 significand = top > 23 ? (integer >> (top - 23)) : (integer << (23 - top));
    if (top > 23) assert((significand << (top - 23)) == integer);
    return (static_cast<U32>(top + exponent + 127) << 23) |
           (static_cast<U32>(significand) & float_fraction_mask);
}

// Positive half values represented in units of the smallest half subnormal.
static U64 half_units(U32 word) {
    assert(word <= max_half);
    const U32 mantissa = word % 1024;
    const U32 exponent = word / 1024;
    return exponent == 0 ? mantissa : U64(1024 + mantissa) << (exponent - 1);
}

struct Reference {
    std::array<U32, half_inf> boundary{};
    std::array<U32, half_inf> midpoint{};

    Reference() {
        for (U32 h = 0; h <= max_half; ++h) {
            const U64 lo = half_units(h);
            const U64 hi = h == max_half ? U64(1) << 40 : half_units(h + 1);
            boundary[h] = encode_float(lo, -24);
            midpoint[h] = encode_float(lo + hi, -25);
        }
        assert(boundary[1] == 0x33800000 && boundary[0x400] == 0x38800000);
        assert(boundary[max_half] == 0x477fe000 && midpoint[max_half] == 0x477ff000);
    }

    U32 lower(U32 magnitude) const {
        const auto beyond = std::upper_bound(boundary.begin(), boundary.end(), magnitude);
        return static_cast<U32>(beyond - boundary.begin() - 1);
    }

    U32 nan_payload(U32 magnitude) const {
        // Integer division keeps the ten highest payload bits. Set the quiet bit.
        return half_inf + (((magnitude - float_inf) / 8192) | 512u);
    }

    U32 toward_zero(U32 input) const {
        const U32 magnitude = input % sign_mask;
        const U32 sign = (input >= sign_mask) ? 32768u : 0u;
        if (magnitude == float_inf) return sign + half_inf;
        if (magnitude > float_inf) return sign + nan_payload(magnitude);
        return sign + lower(magnitude);
    }
};

enum class Rounding { Zero, NearestEven, NearestAway, Positive, Negative, Away };

static U32 native_result(const Reference &ref, U32 input, Rounding rounding) {
    const bool negative = input >= sign_mask;
    const U32 sign = negative ? 0x8000u : 0u;
    const U32 magnitude = input % sign_mask;
    if (magnitude == float_inf) return sign | half_inf;
    if (magnitude > float_inf) return 0x7e00; // model a host that drops NaN sign and payload
    const U32 lower = ref.lower(magnitude);
    if (magnitude == ref.boundary[lower]) return sign | lower;
    bool raise = false;
    switch (rounding) {
    case Rounding::Zero: break;
    case Rounding::NearestEven:
        raise = magnitude > ref.midpoint[lower] ||
                (magnitude == ref.midpoint[lower] && (lower & 1u) != 0);
        break;
    case Rounding::NearestAway: raise = magnitude >= ref.midpoint[lower]; break;
    case Rounding::Positive: raise = !negative; break;
    case Rounding::Negative: raise = negative; break;
    case Rounding::Away: raise = true; break;
    }
    return sign | (lower + U32(raise));
}

static U32 widen(const Reference &ref, U32 half, bool flush) {
    if (flush && half < 0x400) return 0;
    if (half == half_inf) return float_inf;
    if (half > half_inf) return 0x7fc00000;
    return ref.boundary[half];
}

// Unsigned translation of corrected-helper.rs after the two host operations.
static U32 corrected(U32 input, U32 raw, U32 widened) {
    const U32 a = input & 0x7fffffff;
    const U32 sign = (input >> 16) & 0x8000;
    U32 result = (raw & 0x7fff) - U32(widened > a);
    if (a < 0x38800000) {
        const U32 shift = std::min(126u - (a >> 23), 31u);
        result = ((a & 0x7fffff) | 0x800000) >> shift;
    }
    if (a > 0x477fe000) result = 0x7bff;
    if (a == 0x7f800000) result = 0x7c00;
    if (a > 0x7f800000) result = ((a >> 13) & 0x3ff) | 0x7e00;
    return result | sign;
}

static void neighbors(std::set<U32> &values, U32 word) {
    if (word != 0) values.insert(word - 1);
    values.insert(word);
    values.insert(word + 1);
}

static std::set<U32> fixture_inputs(const Reference &ref) {
    std::set<U32> values{0, 1, 0x007fffff, 0x00800000, 0x7f7fffff, float_inf,
                       0x7f800001, 0x7f801fff, 0x7f802000, 0x7fa00000,
                       0x7fbfffff, 0x7fc00000, 0x7fc00001, 0x7fcdeeed, 0x7fffffff};
    for (U32 h : {0u, 1u, 2u, 3u, 0x01ffu, 0x0200u, 0x03ffu, 0x0400u, 0x0401u,
                  0x2fffu, 0x3555u, 0x3bffu, 0x3c00u, 0x3c01u, 0x3c02u,
                  0x4000u, 0x7bfeu, 0x7bffu}) {
        neighbors(values, ref.boundary[h]);
        neighbors(values, ref.midpoint[h]);
    }
    neighbors(values, 0x47800000); // 65,536, the virtual bin after max finite half
    return values;
}

static void print_fixture(const Reference &ref) {
    std::puts("&[");
    for (U32 value : fixture_inputs(ref)) {
        const U32 rtz = ref.toward_zero(value);
        const U32 rne = value > float_inf ? rtz : native_result(ref, value, Rounding::NearestEven);
        std::printf("    Input::new(\"edge-%08x\", 0x%08x, 0x%04x, 0x%04x),\n", value, value, rtz, rne);
    }
    std::puts("]");
}

int main(int argc, char **argv) {
    const Reference ref;
    if (argc == 2 && std::string_view(argv[1]) == "--fixture") {
        print_fixture(ref);
        return 0;
    }
    assert(argc == 1);
    auto values = fixture_inputs(ref);
    for (U32 h = 0; h <= max_half; ++h) {
        neighbors(values, ref.boundary[h]);
        neighbors(values, ref.midpoint[h]);
    }
    // Other f32 intervals and mantissas, deterministic across platforms.
    U32 seed = 5343;
    for (U32 i = 0; i != 200000; ++i) {
        seed ^= seed << 13;
        seed ^= seed >> 17;
        seed ^= seed << 5;
        const U32 bits = seed & 0x7fffffff;
        if (bits <= float_inf) values.insert(bits);
    }
    U64 tested = 0;
    for (U32 positive : values) {
        if (positive > float_inf) continue;
        for (U32 sign : {0u, sign_mask}) {
            const U32 input = positive | sign;
            const U32 expected = ref.toward_zero(input);
            for (auto mode : {Rounding::Zero, Rounding::NearestEven, Rounding::NearestAway,
                              Rounding::Positive, Rounding::Negative, Rounding::Away}) {
                const U32 raw = native_result(ref, input, mode);
                for (bool narrow_flush : {false, true}) {
                    const U32 half = raw & 0x7fff;
                    const U32 narrowed = narrow_flush && half < 0x400 ? (raw & 0x8000) : raw;
                    for (bool widen_flush : {false, true}) {
                        const U32 widened = widen(ref, narrowed & 0x7fff, widen_flush);
                        const U32 actual = corrected(input, narrowed, widened);
                        assert(actual == expected);
                        ++tested;
                    }
                }
            }
        }
    }
    // Check every nonzero payload and both signs under a canonicalizing host.
    U64 tested_nans = 0;
    for (U32 payload = 1; payload < (1u << 23); ++payload) {
        for (U32 sign : {0u, sign_mask}) {
            const U32 input = float_inf + payload + sign;
            assert(corrected(input, 0x7e00, 0x7fc00000) == ref.toward_zero(input));
            ++tested_nans;
        }
    }
    assert(ref.toward_zero(0x33800000) == 1);
    assert(corrected(0x33800000, 0, 0) == 1);
    std::printf("%zu distinct absolute input rows before adding sign and policy variants\n", values.size());
    std::printf("%llu numeric rounding/flush checks; %llu signed NaN payload checks\n",
                static_cast<unsigned long long>(tested), static_cast<unsigned long long>(tested_nans));
}
