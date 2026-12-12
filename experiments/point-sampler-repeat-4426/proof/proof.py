#!/usr/bin/env python3
"""Exact-integer CPU model of the high-product index and FP32 remapping."""

from fractions import Fraction
import random


MASK32 = 0xFFFFFFFF
SIGN = 0x80000000
INF = 0x7F800000
MAX_COORD = 0x41200000
MAX_N = 16384


def signed32(word):
    word &= MASK32
    return word - (1 << 32) if word & SIGN else word


def ratio(word):
    """Decode a finite binary32 bit pattern to an exact integer ratio."""
    e = (word >> 23) & 255
    assert e < 255
    m = (word & 0x7FFFFF) + ((1 << 23) if e else 0)
    if word & SIGN:
        m = -m
    shift = max(e, 1) - 150
    return (m << shift, 1) if shift >= 0 else (m, 1 << -shift)


def round_even(a, b):
    q, r = divmod(a, b)
    return q + (2 * r > b or (2 * r == b and q & 1 != 0))


def rn32(a, b=1):
    """Round an exact rational to binary32 with ties to even."""
    assert b > 0
    sign = SIGN if a < 0 else 0
    a = abs(a)
    if a == 0:
        return 0
    e = a.bit_length() - b.bit_length()
    below_binade = a < (b << e) if e >= 0 else (a << -e) < b
    if below_binade:
        e -= 1
    shift = max(e, -126) - 23
    mantissa = (
        round_even(a, b << shift) if shift >= 0 else round_even(a << -shift, b)
    )
    if e < -126:
        return sign | mantissa
    if mantissa == 1 << 24:
        mantissa >>= 1
        e += 1
    if e > 127:
        return sign | INF
    return sign | ((e + 127) << 23) | (mantissa & 0x7FFFFF)


def mul32(a, b):
    x, y = ratio(a)
    n, d = ratio(b)
    return rn32(x * n, y * d)


def add_bias(word, bias):
    """The special-case model compares only the class of NaN outputs."""
    if (word & 0x7FFFFFFF) > INF or (word == (SIGN | INF) and bias == INF):
        return 0x7FC00000
    if bias == INF:
        return INF
    if (word & 0x7FFFFFFF) == INF:
        return word
    a, b = ratio(word)
    c, d = ratio(bias)
    return rn32(a * d + c * b, b * d)


def guest_target(word, n):
    """Nearest-even n.8 followed by floor, with the exact binary32 operand."""
    num, den = ratio(word)
    return round_even(num * n * 256, den) // 256


def exact_biased_floor(word, n):
    num, den = ratio(word)
    return (num * n * 512 + den) // (den * 512)


def bfi(width, shift, source, base):
    mask = ((1 << width) - 1) << shift
    return ((source << shift) & mask) | (base & ~mask)


def ubfe(width, shift, value):
    return (value >> shift) & ((1 << width) - 1)


def product_words(a, b, signed=True):
    if signed:
        a, b = signed32(a), signed32(b)
    product = a * b
    return (product >> 32) & MASK32, product & MASK32


def encoded_cell(word, n, product_word=0, signed=True):
    sign = signed32(word) >> 31
    magnitude = (word & 0x7FFFFF) | 0x800000
    plain = ((word << 7) & 0x3FFFFF80) | 0x40000000
    inserted = bfi(23, 7, word, 0x40000000)
    exp = ubfe(8, 23, word)
    assert exp == (word & 0x7FFFFFFF) >> 23
    assert inserted == plain == magnitude << 7
    factor = ((inserted ^ sign) - sign) & MASK32
    original = (((magnitude ^ sign) - sign) << 7) & MASK32
    assert factor == original
    scaled_n = (n << 14) & MASK32
    halves = product_words(factor, scaled_n, signed)
    shift = min((130 - exp) & MASK32, 31)
    fixed = signed32(halves[product_word]) >> shift
    return (fixed + 1) >> 9


def domain(word, n):
    return (word & 0x7FFFFFFF) <= MAX_COORD and ((n - 1) & MASK32) <= MAX_N - 1


def index_inputs(n, rng):
    words = set()
    for k in (-10 * n + 1, -n, -1, 0, 1, n, 10 * n):
        center = rn32(512 * k - 1, 512 * n)
        words.update(range(center - 1, center + 2))
    for value in (
        0, 1, 0x7FFFFF, 0x800000,
        0x317FFFFF, 0x31800000, 0x31FFFFFF, 0x32000000,
        0x337FFFFF, 0x33800000, 0x3F7FFFFF, 0x3F800000,
        MAX_COORD - 1, MAX_COORD, rng.randrange(MAX_COORD + 1),
    ):
        words.update((value, value | SIGN))
    return (word for word in words if domain(word, n))


def check_indices():
    assert domain(MAX_COORD, 1) and domain(MAX_COORD | SIGN, MAX_N)
    assert not domain(MAX_COORD + 1, 1) and not domain(0, 0)
    assert not domain(INF + 1, 1) and not domain(0, MAX_N + 1)
    rng = random.Random(4426)
    total = 0
    for n in range(1, MAX_N + 1):
        for word in index_inputs(n, rng):
            got = encoded_cell(word, n)
            assert got == exact_biased_floor(word, n) == guest_target(word, n), (
                hex(word), n, got
            )
            total += 1
    print(f"integer index and bitfield checks across all {MAX_N} dimensions: {total}")

    print("product word-order and signedness sentinels")
    for word, n in ((0x3F800000, 1), (0xBF800000, 1), (0xBE000000, 3)):
        want = guest_target(word, n)
        factor = 0xC0000000 if word & SIGN else 0x40000000
        hi, lo = product_words(factor, n << 14)
        low_word = encoded_cell(word, n, product_word=1)
        wrong_sign = encoded_cell(word, n, signed=False)
        assert low_word != want
        print(
            f"u={word:08x} n={n} high={hi:08x} low={lo:08x} "
            f"exact={want} if_low_word={low_word} if_unsigned={wrong_sign}"
        )
    assert encoded_cell(0xBF800000, 1, signed=False) == 3
    assert encoded_cell(0xBE000000, 3, signed=False) == 1


def center_cells(n):
    limit = 10 * n
    chosen = {0, -1, 1, -limit, -limit + 1, limit - 1, limit}
    for at in (n, 2 * n, 8 * n, 1 << (limit.bit_length() - 1)):
        for change in range(-2, 3):
            for value in (at + change, -at + change):
                if abs(value) <= limit:
                    chosen.add(value)
    return chosen


def center_words(cell, n, r):
    numerator = 2 * cell + 1
    direct = rn32(numerator, 2 * n)
    rn, rd = r
    multiplied = rn32(numerator * rn, 2 * rd)
    return direct, multiplied


def check_centers():
    total = different = 0
    largest_errors = [Fraction(0), Fraction(0)]
    largest_gap = 0
    limits = [Fraction(1, 128), Fraction(1, 128) + Fraction(327681, 1 << 25)]
    full_widths = (1, 2, 3, 5, 7, 127, 255, 257, 1023, 4095, 8191, 16383, 16384)
    for n in range(1, MAX_N + 1):
        reciprocal = ratio(rn32(1, n))
        cells = range(-10 * n, 10 * n + 1) if n in full_widths else center_cells(n)
        for cell in cells:
            direct, multiplied = center_words(cell, n, reciprocal)
            gap = abs(direct - multiplied)
            largest_gap = max(largest_gap, gap)
            different += gap != 0
            total += 1
            for i, word in enumerate((direct, multiplied)):
                num, den = ratio(word)
                delta = abs(2 * num * n - (2 * cell + 1) * den)
                bound = limits[i]
                assert delta * bound.denominator <= 2 * den * bound.numerator
                if delta * largest_errors[i].denominator > 2 * den * largest_errors[i].numerator:
                    largest_errors[i] = Fraction(delta, 2 * den)
                assert (num * n) // den == guest_target(word, n) == cell
                rounded_product = rn32(num * n, den)
                assert guest_target(rounded_product, 1) == cell
    assert largest_gap == 1
    print(f"center pairs {total}, different bits {different}, largest bit-pattern gap {largest_gap}")
    for name, error in zip(("division", "reciprocal"), largest_errors):
        print(f"{name} sample maximum reconstruction error: {error} ({float(error):.12f}) texels")
    for cell in (2, -3):
        d, m = center_words(cell, 3, ratio(rn32(1, 3)))
        print(f"center n=3 cell={cell} divide={d:08x} reciprocal={m:08x}")


def fallback_biases(n):
    if n == 0:
        return INF, INF
    num, den = ratio(rn32(n))
    return rn32(den, 512 * num), mul32(rn32(den, num), 0x3B000000)


def check_fallback():
    rng = random.Random(4096)
    dimensions = set(range(MAX_N + 2))
    dimensions.update((0xFFFFFF, 0x1000000, 0x1000001, 0xFFFFFF80, MASK32))
    dimensions.update(rng.randrange(MASK32 + 1) for _ in range(20000))
    coords = [
        word | sign
        for word in (
            0, 1, 0x7FFFFF, 0x800000, MAX_COORD, MAX_COORD + 1,
            0x7F7FFFFF, INF, INF + 1, 0x7FC00000,
        )
        for sign in (0, SIGN)
    ]
    for n in sorted(dimensions):
        direct, scaled = fallback_biases(n)
        assert direct == scaled and (n == 0 or direct >= 0x800000)
        negative_bias = direct | SIGN
        values = coords + [negative_bias]
        if n:
            values.extend((negative_bias - 1, negative_bias + 1))
        for u in values:
            d = add_bias(u, direct)
            assert d == add_bias(u, scaled)
            assert (d & 0x7FFFFFFF) == 0 or (d & 0x7FFFFFFF) >= 0x800000
            if (u & 0x7FFFFFFF) < 0x800000:
                assert d == direct
    print(f"fallback bit-and-class models for {len(dimensions)} dimensions, including zero")
    print("out-of-range fallback counterexamples")
    upper_binade = 11 << 20
    for u, n in (
        (0x3F7FFFFE, 16385),
        (rn32(upper_binade - 683, 1 << 20), 3),
        (rn32(-upper_binade - 683, 1 << 20), 3),
        (rn32(11 * 1024 - 1, 1024), 3),
    ):
        assert not domain(u, n)
        fallback = add_bias(u, fallback_biases(n)[0])
        num, den = ratio(fallback)
        want = guest_target(u, n)
        floored = (num * n) // den
        grid = guest_target(fallback, n)
        assert grid != want
        print(
            f"u={u:08x} n={n} guest={want} coordinate={fallback:08x} "
            f"host_floor={floored} host_n.8={grid}"
        )


def main():
    for word in (0, 1, 0x7FFFFF, 0x800000, 0x3F7FFFFF, 0x3F800000, 0x7F7FFFFF):
        assert rn32(*ratio(word)) == word
    assert rn32(1, 1 << 150) == 0
    assert rn32(-1, 1 << 150) == SIGN
    assert rn32(3, 1 << 150) == 2
    assert rn32((1 << 24) + 1, 1 << 24) == 0x3F800000
    assert rn32((1 << 24) + 3, 1 << 24) == 0x3F800002
    check_indices()
    check_centers()
    check_fallback()


if __name__ == "__main__":
    main()
