#!/usr/bin/env python3
"""Emit GFX10 synthetic shader bodies and independent FP32 expectations."""

import argparse
from collections import Counter
import struct


SIGN = 0x80000000
ABS = 0x7FFFFFFF
MAX_STEPS = 8192
V_MOV, V_CVT_I, V_CVT_U = 1, 5, 6
V_LEGACY, V_MUL, V_SHIFT, V_XOR = 7, 8, 0x1A, 0x1D
MUBUF_STORE_OFFEN = (0x38 << 26) | (0x1C << 18) | (1 << 12)
# Second dword of buffer_store_dword v1, v7, s[8:11], 0 offen.
STORE_FIELDS = (0x80 << 24) | (2 << 16) | (1 << 8) | 7
PHASES = ((2, 3), (3, 4), (4, 2))
MODES = ("ss", "su", "us", "uu")

MUL_TIMING = (
    (0x3F810080, 0x3F808000, 0x3F7F0000, 0),
    (0xBF612345, 0xBF804000, 0x3F7F8000, 0),
    (0x3F9FFFFF, 0x3F802000, 0xBF7FC000, 0),
    (0x3F400000, 0x3F808000, 0xBF7F0000, 0),
)
CONVERTED_TIMING = (
    (0x3F812345, 0x000B4123, 0x80512345, 0x0012493B),
    (0xBF912345, 0x8013579B, 0x006637E1, 0x000BCD21),
    (0x40854321, 0x00793713, 0x8048526B, 0x80110001),
    (0x41003021, 0x8010C395, 0x00142C20, 0x00443729),
)
MUL_EDGES = tuple(
    (a, b, 0, 0)
    for a, b in (
        (SIGN, 0x40400000), (0, 0xC0400000), (0xC0400000, 0),
        (0x40400000, SIGN), (SIGN, 0xC0400000), (SIGN, SIGN),
        (0xC0400000, 0x40000000),
    )
)
# At depth 1 the XORs start with zero, so the first two salts drive the casts.
CONVERTED_EDGES = tuple(
    (0, a, b, 0)
    for a, b in (
        (0x01000001, 1), (0x01000003, 1), (0xFEFFFFFF, 1),
        (0x7FFFFFFF, 1), (0x80000000, 1), (0xFFFFFFFF, 1),
        (0, 0xFFFFFFFD), (0xFFFFFFFD, 0), (2, 0xFFFFFFFD),
        (0x01000001, 0x80000001), (0xFFFFFFFF, 0xFFFFFFFF),
    )
)


def vop1(op, dst, src0):
    return 0x7E000000 | (dst << 17) | (op << 9) | src0


def vop2(op, dst, src1, src0):
    return (op << 25) | (dst << 17) | (src1 << 9) | src0


def vgpr(index):
    return 256 + index


def mul_chain(steps, plain=False):
    """v1 is the state and v2/v3 are the two runtime FP32 factors."""
    op = V_MUL if plain else V_LEGACY
    return [vop2(op, 1, 2 + (i % 2), vgpr(1)) for i in range(steps)]


def converted_chain(steps, mode, plain=False):
    """Use both signednesses and keep both conversions dependent on v1."""
    cast_a, cast_b = (V_CVT_I if sign == "s" else V_CVT_U for sign in mode)
    op = V_MUL if plain else V_LEGACY
    words = []
    for i in range(steps):
        a, b = PHASES[i % len(PHASES)]
        words.extend(
            (
                vop2(V_XOR, 5, 1, vgpr(a)),
                vop2(V_XOR, 6, 1, vgpr(b)),
                vop1(cast_a, 5, vgpr(5)),
                vop1(cast_b, 6, vgpr(6)),
                vop2(op, 1, 6, vgpr(5)),
            )
        )
    return words


def body(kind, steps, mode, plain, indexed):
    core = mul_chain(steps, plain) if kind == "mul" else converted_chain(steps, mode, plain)
    if not indexed:
        return core + [vop1(V_MOV, 0, vgpr(1))]

    # build_two_view_cs leaves v0 as the group-thread X index and keeps
    # the four inputs in SGPRs. v7 is the byte address throughout.
    prefix = [vop2(V_SHIFT, 7, 0, 130)]
    prefix.extend(vop1(V_MOV, i + 1, i) for i in range(4))
    prefix.append(vop2(V_XOR, 1, 1, vgpr(0)))
    return prefix + core + [MUBUF_STORE_OFFEN, STORE_FIELDS]


def encode_dyadic(mag, shift, sign=0):
    """Encode exact mag * 2**shift in binary32, rounding ties to even."""
    if not mag:
        return sign
    width = mag.bit_length()
    e = width - 1 + shift
    cut = width - 24
    if cut > 0:
        sig, rest = divmod(mag, 1 << cut)
        half = 1 << (cut - 1)
        sig += rest > half or (rest == half and sig & 1 != 0)
        if sig == 1 << 24:
            sig >>= 1
            e += 1
    else:
        sig = mag << -cut
    assert -126 <= e <= 127, "test arithmetic must stay normal"
    return sign | ((e + 127) << 23) | (sig & 0x7FFFFF)


def int_operand(word, signed):
    return word - (1 << 32) if signed and word & SIGN else word


def cast_bits(word, signed):
    n = int_operand(word, signed)
    return encode_dyadic(abs(n), 0, SIGN if n < 0 else 0)


def normal_fields(word):
    exp = (word >> 23) & 255
    assert 0 < exp < 255, "expected a normal binary32 operand"
    return 0x800000 | (word & 0x7FFFFF), exp - 150


def multiply_bits(a, b, plain=False):
    sign = (a ^ b) & SIGN
    if a & ABS == 0 or b & ABS == 0:
        return sign if plain else 0
    ma, ea = normal_fields(a)
    mb, eb = normal_fields(b)
    return encode_dyadic(ma * mb, ea + eb, sign)


def reference(kind, steps, mode, plain, roots, lane=0, timed=False):
    state = roots[0] ^ lane
    minimum, maximum = 1 << 32, 0
    for i in range(steps):
        if kind == "mul":
            state = multiply_bits(state, roots[1 + (i % 2)], plain)
        else:
            a, b = PHASES[i % len(PHASES)]
            a = cast_bits(state ^ roots[a - 1], mode[0] == "s")
            b = cast_bits(state ^ roots[b - 1], mode[1] == "s")
            state = multiply_bits(a, b, plain)
        mag = state & ABS
        minimum = min(minimum, mag)
        maximum = max(maximum, mag)
        if timed:
            lo, hi = (0x3F000000, 0x40000000) if kind == "mul" else (0x5C800000, 0x5F800000)
            assert lo <= mag <= hi, (kind, mode, i, hex(state))
    return state, minimum, maximum


def from_bits(word):
    return struct.unpack("<f", struct.pack("<I", word))[0]


def host_bits(value):
    return struct.unpack("<I", struct.pack("<f", value))[0]


def execute_words(words, roots, indexed=False, lane=0):
    """Decode the emitted subset and run it with a separate binary64 oracle."""
    regs = [None] * 8
    regs[0] = lane
    if not indexed:
        regs[1:5] = roots
    counts = Counter()

    def reg(index):
        assert regs[index] is not None, f"read before write in v{index}"
        return regs[index]

    def src(bits):
        if bits < 4:
            return roots[bits]
        if bits == 130:
            return 2
        assert 256 <= bits < 264
        return reg(bits - 256)

    i = 0
    while i < len(words):
        word = words[i]
        if word == MUBUF_STORE_OFFEN:
            assert indexed and i + 2 == len(words) and words[i + 1] == STORE_FIELDS
            assert reg(7) == lane * 4
            return reg(1), counts
        dst = (word >> 17) & 255
        a = src(word & 511)
        if word >> 25 == 0x3F:
            op = (word >> 9) & 255
            counts[("vop1", op)] += 1
            if op == V_MOV:
                regs[dst] = a
            else:
                assert op in (V_CVT_I, V_CVT_U)
                regs[dst] = host_bits(float(int_operand(a, op == V_CVT_I)))
        else:
            op = word >> 25
            b = reg((word >> 9) & 255)
            counts[("vop2", op)] += 1
            if op in (V_LEGACY, V_MUL):
                lhs, rhs = from_bits(a), from_bits(b)
                regs[dst] = 0 if op == V_LEGACY and (lhs == 0 or rhs == 0) else host_bits(lhs * rhs)
            elif op == V_SHIFT:
                regs[dst] = (b << a) & 0xFFFFFFFF
            else:
                assert op == V_XOR
                regs[dst] = a ^ b
        i += 1
    assert not indexed
    return reg(0), counts


def verify_case(kind, steps, mode, plain, roots, indexed=False, lane=0, timed=False):
    words = body(kind, steps, mode, plain, indexed)
    expected, lo, hi = reference(kind, steps, mode, plain, roots, lane, timed)
    observed, counts = execute_words(words, roots, indexed, lane)
    assert counts[("vop2", V_MUL if plain else V_LEGACY)] == steps
    want_conversions = 2 * steps if kind == "converted" else 0
    assert counts[("vop1", V_CVT_I)] + counts[("vop1", V_CVT_U)] == want_conversions
    assert counts[("vop2", V_XOR)] == want_conversions + indexed
    assert observed == expected, (kind, mode, steps, lane, hex(observed), hex(expected))
    return expected, lo, hi


def check():
    assert cast_bits(0x01000001, False) == 0x4B800000
    assert cast_bits(0x01000003, False) == 0x4B800002
    assert cast_bits(0xFEFFFFFF, True) == 0xCB800000
    assert cast_bits(0x80000000, True) == 0xCF000000
    assert cast_bits(0xFFFFFFFF, False) == 0x4F800000
    depths = (0, 1, 2, 17, 128, 512, 2048, MAX_STEPS)
    shapes = [("mul", "ss", MUL_TIMING)]
    shapes += [("converted", mode, CONVERTED_TIMING) for mode in MODES]
    for kind, mode, cases in shapes:
        count = 0
        minimum, maximum = 1 << 32, 0
        for steps in depths:
            witness = False
            endpoints = set()
            for roots in cases:
                legacy, lo, hi = verify_case(kind, steps, mode, False, roots, timed=True)
                plain, _, _ = verify_case(kind, steps, mode, True, roots, timed=True)
                assert legacy == plain
                endpoints.add(legacy)
                if steps:
                    minimum, maximum = min(minimum, lo), max(maximum, hi)
                    witness |= legacy != reference(kind, steps - 1, mode, False, roots)[0]
                count += 2
            assert not steps or witness, (kind, mode, steps)
            assert len(endpoints) > 1, (kind, mode, steps)
        for roots in cases:
            for lane in range(32):
                verify_case(kind, 17, mode, False, roots, True, lane, timed=True)
                count += 1
        print(f"{kind} {mode} {count} final words, normal magnitude bits "
              f"{minimum:08x}..{maximum:08x}")

    for kind, mode, cases in [("mul", "ss", MUL_EDGES)] + [
        ("converted", mode, CONVERTED_EDGES) for mode in MODES
    ]:
        zero_sign_differences = 0
        for roots in cases:
            legacy = verify_case(kind, 1, mode, False, roots)[0]
            plain = verify_case(kind, 1, mode, True, roots)[0]
            if legacy != plain:
                assert legacy == 0 and plain == SIGN
                zero_sign_differences += 1
        assert (zero_sign_differences > 0) == (kind == "mul" or mode != "uu")
        print(f"{kind} {mode} {len(cases)} edge rows, {zero_sign_differences} negative-zero controls")

    seed, a, b, _ = MUL_TIMING[0]
    sequential = multiply_bits(multiply_bits(seed, a), b)
    combined = multiply_bits(seed, multiply_bits(a, b))
    assert (sequential, combined) == (0x3F80FFFE, 0x3F80FFFF)
    print(f"reassociation seed={seed:08x} a={a:08x} b={b:08x} "
          f"per_operation={sequential:08x} combined={combined:08x}")


def emit(args):
    choices = {
        ("mul", "timing"): MUL_TIMING, ("mul", "edge"): MUL_EDGES,
        ("converted", "timing"): CONVERTED_TIMING,
        ("converted", "edge"): CONVERTED_EDGES,
    }
    roots = choices[args.kind, args.cases]
    words = body(args.kind, args.steps, args.mode, args.plain, args.indexed)
    print("const BODY: &[u32] = &[")
    for i in range(0, len(words), 8):
        print("    " + ", ".join(f"0x{word:08x}" for word in words[i:i + 8]) + ",")
    print("];\nconst CASES: &[[u32; 4]] = &[")
    for row in roots:
        print("    [" + ", ".join(f"0x{word:08x}" for word in row) + "],")
    print("];\nconst EXPECTED: &[u32] = &[")
    for row in roots:
        line = []
        for lane in range(32 if args.indexed else 1):
            want = verify_case(
                args.kind, args.steps, args.mode, args.plain, row,
                args.indexed, lane, timed=args.cases == "timing",
            )[0]
            line.append(f"0x{want:08x}")
        for i in range(0, len(line), 8):
            print("    " + ", ".join(line[i:i + 8]) + ",")
    print("];")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command")
    gen = sub.add_parser("emit", help="print Rust constants for an existing test helper")
    gen.add_argument("kind", choices=("mul", "converted"))
    gen.add_argument("--steps", type=int, default=128)
    gen.add_argument("--mode", choices=MODES, default="ss")
    gen.add_argument("--plain", action="store_true")
    gen.add_argument("--indexed", action="store_true")
    gen.add_argument("--cases", choices=("timing", "edge"), default="timing")
    args = parser.parse_args()
    if args.command != "emit":
        check()
        return
    if not 0 <= args.steps <= MAX_STEPS:
        parser.error(f"steps must be in 0..{MAX_STEPS}")
    if args.cases == "edge" and (args.steps != 1 or args.indexed):
        parser.error("edge probes require --steps 1 without the lane-dependent seed")
    emit(args)


if __name__ == "__main__":
    main()
