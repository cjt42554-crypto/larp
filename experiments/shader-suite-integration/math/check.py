#!/usr/bin/env python3
"""Check the 16-bit point-coordinate helper using exact rational arithmetic."""

from fractions import Fraction
from random import Random


BIAS = Fraction(1, 512)
HALF = Fraction(1, 2)
LIMIT = 0x41200000  # 10.0
SIGN = 0x80000000
MASK32 = 0xFFFFFFFF
FRAC = 0x007FFFFF


def word_value(word):
    e = (word >> 23) & 255
    assert e < 255
    m = (word & FRAC) + ((1 << 23) if e else 0)
    shift = (e or 1) - 150
    m = -m if word & SIGN else m
    return Fraction(m << shift) if shift >= 0 else Fraction(m, 1 << -shift)


def nearest_even(num, den):
    low, remainder = divmod(num, den)
    twice = 2 * remainder
    return low + (twice > den or (twice == den and low % 2))


def rounded_word(x):
    """Binary32 round-to-nearest-even, retaining subnormals."""
    sign = SIGN if x < 0 else 0
    if not x:
        return sign
    num, den = abs(x.numerator), x.denominator
    e = num.bit_length() - den.bit_length()
    if (num << max(0, -e)) < (den << max(0, e)):
        e -= 1
    e = max(e, -126)
    shift = 23 - e
    m = nearest_even(num << max(0, shift), den << max(0, -shift))
    if m == 1 << 24:
        m >>= 1
        e += 1
    exponent = e + 127 if m >= 1 << 23 else 0
    assert exponent < 255
    return sign | (exponent << 23) | (m & FRAC)


def rn(x):
    return word_value(rounded_word(x))


def floor(x):
    return x.numerator // x.denominator


def in_range(word, n):
    return (word & (SIGN - 1)) <= LIMIT and ((n - 1) & MASK32) <= 16383


def signed_residue(word, n):
    e = (word >> 23) & 255
    mask = MASK32 if word & SIGN else 0
    raw_signed = ((word ^ mask) - mask) & MASK32
    offset = 1 << min((141 - e) & MASK32, 16)
    residue = (raw_signed * n + offset) & MASK32
    sign_word = (residue << 16) & MASK32
    return (sign_word >> 16) - (65536 if sign_word & SIGN else 0)


def reuse_center(word, n, a):
    k = floor(a)
    correct = a == k and signed_residue(word, n) < 0
    return k + (-HALF if correct else HALF)


def plainbits_cell(word, n):
    e = (word >> 23) & 255
    packed = ((word << 7) & 0x3FFFFF80) | 0x40000000
    factor = -packed if word & SIGN else packed
    high = (factor * (n << 14)) >> 32
    fixed = high >> min((130 - e) & MASK32, 31)
    return (fixed + 1) >> 9


def around(x, radius):
    word = rounded_word(x)
    sign = word & SIGN
    magnitude = word & (SIGN - 1)
    return (sign | bits for bits in range(max(0, magnitude - radius), magnitude + radius + 1))


def cases():
    random = Random(4926)
    extra = {1, 3, 5, 17, 257, 1023, 1024, 1025, 3276, 3277, 6192, 6553,
             6554, 8191, 8192, 8193, 13107, 13108, 16383, 16384}
    for n in range(1, 16385):
        targets = (0, -1, 1, random.randint(-10*n, 10*n))
        words = {w for k in targets for w in around((k - BIAS) / n, 1)}
        words.update((LIMIT, LIMIT - 1, LIMIT | SIGN, (LIMIT - 1) | SIGN))
        words.add(random.getrandbits(1) * SIGN | random.randrange(LIMIT))
        if n in extra:
            words.update((0, SIGN, 1, SIGN | 1, FRAC, SIGN | FRAC))
            for e in range(1, 131):
                for shift in (-1, 0, 1):
                    word = (e << 23) + shift
                    words.update((word, word | SIGN))
            for j in range(18):
                for k in (-1 << j, 1 << j):
                    if abs(k) <= 10*n:
                        words.update(around((k - BIAS) / n, 8))
        yield n, sorted(w for w in words if in_range(w, n))


def check():
    count = differences = 0
    edges = [0, 0]
    max_residue = [0, 0]
    wrong_with_15_bits = [None, None]
    diff_example = edge_example = None
    for n, words in cases():
        inv = rn(Fraction(1, n))
        for word in words:
            z = word_value(word) * n
            exact = z + BIAS
            cell = floor(exact)
            assert plainbits_cell(word, n) == cell, (hex(word), n, cell)
            fused = rn(exact)
            split = rn(rn(z) + BIAS)
            if fused != split:
                differences += 1
                if diff_example is None:
                    diff_example = (word, n, rounded_word(fused), rounded_word(split), cell)
            e = (word >> 23) & 255
            for mode, candidate in enumerate((fused, split)):
                center = reuse_center(word, n, candidate)
                assert center == cell + HALF, (hex(word), n, mode, candidate, cell, center)
                if candidate.denominator == 1:
                    assert e >= 104, (hex(word), n, mode, candidate)
                    residual = (exact - candidate) * (1 << (150 - e))
                    assert signed_residue(word, n) == residual, (hex(word), n, mode, residual)
                    edges[mode] += 1
                    max_residue[mode] = max(max_residue[mode], abs(residual))
                    narrow_negative = bool(int(residual) & (1 << 14))
                    if wrong_with_15_bits[mode] is None and narrow_negative != (residual < 0):
                        wrong_with_15_bits[mode] = (word, n, residual, floor(candidate) - narrow_negative, cell)
            if edge_example is None and (fused.denominator == 1) != (split.denominator == 1):
                edge_example = (word, n, rounded_word(fused), rounded_word(split), cell)
            reconstructed = n * rn(center * inv)
            assert floor(reconstructed) == cell, (hex(word), n, reconstructed, cell)
            for scaled in (reconstructed, rn(reconstructed)):
                grid = nearest_even(scaled.numerator * 256, scaled.denominator)
                assert grid // 256 == cell, (hex(word), n, grid, cell)
            count += 1
    for label, example in (("different candidates", diff_example), ("different edge flags", edge_example)):
        assert example is not None
        word, n, fused, split, cell = example
        print(f"{label}: u={word:08x} n={n} fused={fused:08x} split={split:08x} tap={cell}")
    for mode, example in zip(("fused", "split"), wrong_with_15_bits):
        if example is not None:
            word, n, residual, wrong, cell = example
            print(f"signed-15 mutation, {mode}: u={word:08x} n={n} R={residual} gives tap {wrong} instead of {cell}")
    assert wrong_with_15_bits[1] is not None

    for word, n in ((LIMIT + 1, 1), (SIGN | (LIMIT + 1), 1), (0, 0), (0, 16385),
                    (0, MASK32), (0x7F800000, 1), (0x7FC00000, 1), (0xFFC00000, 1)):
        assert not in_range(word, n), (hex(word), n)

    u = 0x3F7F8000
    assert word_value(u) + BIAS == 1
    bad = word_value(0x3F7FFFFF)
    assert floor(reuse_center(u, 1, bad)) == 0
    assert floor(reuse_center(u, 1, rn(word_value(u) + BIAS))) == 1
    print("approximate-candidate negative control: exact u=3f7f8000 n=1, a=3f7fffff gives tap 0 instead of 1")
    print(f"{count} coordinate/dimension pairs across all 16384 dimensions")
    print(f"{differences} fused/split candidate disagreements with matching final centers")
    print(f"integer edges fused={edges[0]} split={edges[1]}")
    print(f"maximum |scaled residue| fused={max_residue[0]} split={max_residue[1]}")
    print("both CPU modes agree with the exact floor and signed-high plainbits center")


if __name__ == "__main__":
    check()
