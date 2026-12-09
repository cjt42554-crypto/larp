"""Check the production readback with an exact binary32 RNE model."""

from collections import defaultdict
import csv
from pathlib import Path
import sys

from fp_oracle import INF, MAGNITUDE, QNAN, SIGN, as_f32, cases, equal, finite, model


PAIRED_CASES = (
    "positive-cancellation", "negative-cancellation", "finite-exact",
    "zero-80000000-40000000-80000000-slot0", "positive-overflow-cancel",
)

EDGE_CASES = (
    ("positive-overflow-cancel", (0x7F7FFFFF, 0x40000000, 0xFF7FFFFF)),
    ("negative-overflow-cancel", (0xFF7FFFFF, 0x40000000, 0x7F7FFFFF)),
    ("near-overflow-cancel", (0x7F7FFFFF, 0x3F800001, 0xFF7FFFFF)),
    ("intermediate-overflow-and-neg-inf", (0x7F7FFFFF, 0x40000000, 0xFF800000)),
    ("max-finite-no-overflow", (0x7F7FFFFF, 0x3F800000, 0)),
    ("max-finite-sum-overflows", (0x7F7FFFFF, 0x3F800000, 0x7F7FFFFF)),
    ("opposite-infinities", (0x7F800000, 0x3F800000, 0xFF800000)),
    ("same-infinities", (0x7F800000, 0xBF800000, 0xFF800000)),
    ("negative-infinity-times-negative", (0xFF800000, 0xBF800000, 0x3F800000)),
    ("nan-factor", (0x7FC00ABC, 0x3F800000, 0x3F800000)),
    ("nan-addend", (0x3F800000, 0x3F800000, 0xFFC00ABC)),
    ("minus-zero", (SIGN, 0x3F800000, SIGN)),
    ("opposite-zero", (SIGN, 0x3F800000, 0)),
    ("exact-cancellation", (0x3F800000, 0x3F800000, 0xBF800000)),
)

PATHS = ("fmac_e32", "fmac_e64", "fma", "fma_neg", "fmaak", "fmamk", "mad", "explicit_mul_add")


def reference(a, b, c, *, fused):
    abs_a, abs_b, abs_c = (op & MAGNITUDE for op in (a, b, c))
    sign = (a ^ b) & SIGN
    if max(abs_a, abs_b, abs_c) > INF:
        return QNAN
    if max(abs_a, abs_b) == INF:
        if min(abs_a, abs_b) == 0:
            return QNAN
        return QNAN if abs_c == INF and (c & SIGN) != sign else sign | INF
    product = finite(a) * finite(b)
    if not fused:
        rounded = as_f32(product, bool(sign))
        if (rounded & MAGNITUDE) == INF:
            return QNAN if abs_c == INF and (c & SIGN) != sign else rounded
        product = finite(rounded)
    if abs_c == INF:
        return c
    addend = finite(c)
    negative_zero = not product and not addend and bool(sign and c & SIGN)
    return as_f32(product + addend, negative_zero)


def vectors():
    original = []
    for index, (label, operands) in enumerate(cases()):
        for fused in (False, True):
            assert equal(reference(*operands, fused=fused), model(*operands, fused=fused, legacy=False))
        original.append(("finite" if index < 51 else "zero", label, operands))
    return original + [("edge", label, operands) for label, operands in EDGE_CASES]


def effective(path, lane, inputs):
    a, b, c = inputs
    if path == "fma_neg" or (path == "lane_pairs" and lane >= 32):
        return a ^ SIGN, b, c ^ SIGN
    if path == "fmamk":
        return a, 0x3F800001, c
    if path == "fmaak":
        return a, b, 0xBF800002
    return inputs


def summarize(filename):
    inputs = {label: (group, values) for group, label, values in vectors()}
    counts = defaultdict(lambda: [0, 0, 0, 0, 0])
    keys = set()
    with open(filename, newline="") as source:
        for row in csv.DictReader(source, delimiter="\t"):
            path, wave, group, label, lane = (row[key] for key in ("path", "wave", "group", "case", "lane"))
            case = path, wave, group, label, int(lane)
            assert case not in keys, case
            keys.add(case)
            expected_group, values = inputs[label]
            assert expected_group == group, case
            values = effective(path, int(lane), values)
            assert values == tuple(int(row[c], 16) for c in "abc"), case
            observed = int(row["readback"], 16)
            fused = reference(*values, fused=True)
            separate = reference(*values, fused=False)
            bucket = counts[path, wave, group]
            bucket[0] += 1
            bucket[1] += equal(fused, observed)
            bucket[2] += equal(separate, observed)
            bucket[3] += not equal(fused, separate)
            bucket[4] += not equal(fused, observed) and not equal(separate, observed)

    expected_keys = {
        (path, wave, group, label, 0)
        for path in PATHS for wave in ("32", "64") for label, (group, _) in inputs.items()
    }
    if not Path(filename).stem.endswith("warp"):
        expected_keys |= {
            ("lane_pairs", "64", inputs[label][0], label, lane)
            for label in PAIRED_CASES for lane in range(64)
        }
    assert keys == expected_keys, (keys - expected_keys, expected_keys - keys)
    return counts


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print("group\tcase\ta\tb\tc")
        for group, label, values in vectors():
            print(group, label, *(f"{x:08x}" for x in values), sep="\t")
    else:
        print("file\tpath\twave\tgroup\ttotal\tfused\tseparate\tdistinguishing\tneither")
        for file in sys.argv[1:]:
            for key, counts in summarize(file).items():
                print(Path(file).stem, *key, *counts, sep="\t")
