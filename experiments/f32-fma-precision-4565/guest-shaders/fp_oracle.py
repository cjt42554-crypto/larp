from fractions import Fraction
import random


SIGN = 0x80000000
MAGNITUDE = 0x7FFFFFFF
INF = 0x7F800000
QNAN = 0x7FC00000
SEED = 4525


def exponent_scale(exponent):
    if exponent < 0:
        return Fraction(1, 1 << -exponent)
    return Fraction(1 << exponent)


def finite(bits):
    exponent = (bits >> 23) & 0xFF
    mantissa = bits & ((1 << 23) - 1)
    assert exponent != 0xFF
    if exponent:
        mantissa |= 1 << 23
    value = mantissa * exponent_scale(max(exponent, 1) - 150)
    return -value if bits & SIGN else value


def as_f32(value, negative_zero=False):
    if not value:
        return SIGN if negative_zero else 0
    sign = SIGN if value < 0 else 0
    magnitude = abs(value)
    exponent = magnitude.numerator.bit_length() - magnitude.denominator.bit_length()
    if magnitude < exponent_scale(exponent):
        exponent -= 1
    exponent = max(exponent, -126)
    scaled = magnitude / exponent_scale(exponent - 23)
    significand, rem = divmod(scaled.numerator, scaled.denominator)
    twice = 2 * rem
    if twice > scaled.denominator or (twice == scaled.denominator and significand & 1):
        significand += 1
    if significand == 1 << 24:
        significand >>= 1
        exponent += 1
    if exponent > 127:
        return sign | INF
    if significand < 1 << 23:
        assert exponent == -126
        return sign | significand
    return sign | ((exponent + 127) << 23) | (significand & ((1 << 23) - 1))


def model(a, b, c, *, fused, legacy):
    flip_sign = bool((a ^ b) & SIGN)
    zero_factor = not a & MAGNITUDE or not b & MAGNITUDE
    if legacy and zero_factor:
        product = Fraction(0)
        flip_sign = False
    elif zero_factor and max(a & MAGNITUDE, b & MAGNITUDE) >= INF:
        return QNAN
    else:
        product = finite(a) * finite(b)
    if not fused:
        rounded_product = as_f32(product, flip_sign)
        product = finite(rounded_product)
        flip_sign = bool(rounded_product & SIGN)
    addend = finite(c)
    negative_zero = not product and not addend and flip_sign and bool(c & SIGN)
    return as_f32(product + addend, negative_zero)


def equal(expected, actual):
    if expected & MAGNITUDE > INF:
        return actual & MAGNITUDE > INF
    return expected == actual


def cases():
    result = [
        ("positive-cancellation", (0x3F800001, 0x3F800001, 0xBF800002)),
        ("negative-cancellation", (0xBF800001, 0x3F800001, 0x3F800002)),
        ("finite-exact", (0x3FC00000, 0x40800000, 0xBF000000)),
    ]
    rng = random.Random(SEED)

    def normal():
        return (rng.randrange(2) << 31) | (rng.randrange(113, 142) << 23) | rng.randrange(1 << 23)

    for i in range(32):
        a, b = normal(), normal()
        c = as_f32(finite(a) * finite(b)) ^ SIGN
        result.append((f"cancel-{i}", (a, b, c)))
    for i in range(16):
        result.append((f"finite-{i}", (normal(), normal(), normal())))
    for zero in [0, SIGN]:
        for other in [0x40000000, 0xC0000000, INF, SIGN | INF, QNAN | 0x334]:
            for addend in [0x3F800000, 0xC0000000, 0, SIGN]:
                for pos, factors in enumerate([(zero, other), (other, zero)]):
                    name = f"zero-{zero:08x}-{other:08x}-{addend:08x}-slot{pos}"
                    result.append((name, (*factors, addend)))
    return result
