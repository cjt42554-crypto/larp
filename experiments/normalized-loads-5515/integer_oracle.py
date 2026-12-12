"""Exhaustively cross-check the fixture's f64 -> f32 reference without GPU input."""
import struct


def nearest_bits(numerator, denominator):
    """Round a nonnegative fraction at most one to binary32, ties to even."""
    if not numerator:
        return 0
    exponent = 0
    while numerator < denominator:
        numerator <<= 1
        exponent -= 1
    if not (-126 <= exponent <= 0):
        raise ValueError("fixture assumes normal magnitudes")
    mantissa, remainder = divmod(numerator << 23, denominator)
    if 2 * remainder > denominator or (2 * remainder == denominator and mantissa & 1):
        mantissa += 1
    return ((exponent + 126) << 23) + mantissa


def main():
    count = 0
    for width in (8, 10, 16):
        for signed in (False, True):
            size = 1 << width
            limit = (size >> int(signed)) - 1
            for index in range(size):
                code = index if index <= limit else max(index - size, -limit)
                expected = nearest_bits(abs(code), limit) | ((code < 0) << 31)
                rounded = struct.unpack("<I", struct.pack("<f", code / limit))[0]
                if expected != rounded:
                    raise ValueError((width, signed, index, hex(expected), hex(rounded)))
                count += 1
    if count != 133632:
        raise ValueError(count)
    print(f"Integer oracle matched {count} reference bit patterns")


if __name__ == "__main__":
    main()
