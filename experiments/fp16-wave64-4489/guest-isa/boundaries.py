"""Check two prior host-path witnesses and the boundary around the smallest normal."""

import argparse
from pathlib import Path

from read import Hip, pack, save_csv


CASES = [
    ("prior-host-double-round", (0x3C01, 0x3C02, 0xBC00)),
    ("prior-host-min-subnormal", (0x0400, 0x1400, 0x0000)),
]
for sign, mask in (("positive", 0), ("negative", 0x8000)):
    for a in (0x37FF, 0x3800, 0x3801, 0x39FF, 0x3A00, 0x3A01, 0x3BFF, 0x3C00, 0x3C01, 0x4000):
        CASES.append((f"{sign}-subnormal-addend-{a:04x}", (a ^ mask, 0x0001, 0x03FF ^ mask)))
    for b in (0x3BFE, 0x3BFF, 0x3C00, 0x3C01):
        CASES.append((f"{sign}-normal-operands-{b:04x}", (0x0400 ^ mask, b, 0x0000 ^ mask)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("objects", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--device", type=int, default=0)
    args = parser.parse_args()
    hi = [(i + 7) % len(CASES) for i in range(len(CASES))]
    inputs = [pack(low, CASES[j][1]) for (_, low), j in zip(CASES, hi, strict=True)]
    hip = Hip(args.device)
    rows = []
    for mode in ("rne-keep", "rne-flush-out", "rtz-keep", "rtz-flush-out"):
        results = hip.execute(args.objects.resolve() / f"{mode}.hsaco", "half_probe", inputs, 4)
        high = {j: result[2] >> 16 for j, result in zip(hi, results, strict=True)}
        for index, ((label, triple), (scalar, acc, packed, observed)) in enumerate(zip(CASES, results, strict=True)):
            if (packed & 0xffff) != high[index] or scalar != acc or scalar != high[index]:
                raise AssertionError((label, triple, scalar, acc, packed, high[index]))
            rows.append((mode, label, *(f"{n:04x}" for n in triple),
                         f"{scalar:04x}", f"{acc:04x}", f"{packed & 0xffff:04x}",
                         f"{high[index]:04x}", f"{observed:03x}"))
    save_csv(args.output, ("mode", "case", "a", "b", "c", "fma", "fmac", "packed_low", "packed_high", "mode_b10"), rows)


if __name__ == "__main__":
    main()
