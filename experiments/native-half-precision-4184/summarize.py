"""Summarize the tested device and path against independent SoftFloat models."""

from collections import defaultdict
import argparse
import csv
from pathlib import Path
import sys


def rows(path):
    with path.open(newline="") as tsv:
        return list(csv.DictReader(tsv, delimiter="\t"))


def normal(bits):
    return 0x0400 <= (bits & 0x7FFF) < 0x7C00


def subnormal(bits):
    return 0 < (bits & 0x7FFF) < 0x0400


def nan(bits):
    return (bits & 0x7FFF) > 0x7C00


def agrees(want, got):
    return want == got or nan(want) and nan(got)


def case_groups(ref):
    a, b, c = ref["a"], ref["b"], ref["c"]
    fused = ref["fused"]
    yield "all"
    if all((bits & 0x7FFF) < 0x7C00 for bits in (a, b, c)):
        yield "finite_inputs"
    if all(map(normal, (a, b, c, ref["product"], fused, ref["split"]))) and fused != ref["split"]:
        yield "normal_split_witness"
    if any(map(subnormal, (a, b, c))):
        yield "subnormal_input"
        if normal(fused) and fused != ref["fused_input_flush"]:
            yield "subnormal_input_changes_normal_fused"
    elif subnormal(fused):
        yield "subnormal_fused_with_no_subnormal_input"
    if fused == 0x0000:
        yield "fused_positive_zero"
    if fused == 0x8000:
        yield "fused_negative_zero"
    if nan(fused):
        yield "fused_nan"


def main():
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oracle", type=Path, default=root / "oracle.tsv")
    parser.add_argument("--results", type=Path, default=root)
    args = parser.parse_args()
    reference = rows(args.oracle)
    assert len(reference) == 3305
    oracle = [
        {key: int(value, 10 if key == "case" else 16) for key, value in row.items()}
        for row in reference
    ]
    original = [
        [int(token, 16) for token in line.split()]
        for line in (root / "inputs.txt").read_text().splitlines()
        if line and not line.startswith("#")
    ]
    assert len(original) == len(oracle)
    agree_original = 0
    for i, (ref, (a, b, c, rne, _)) in enumerate(zip(oracle, original, strict=True)):
        assert (ref["case"], ref["a"], ref["b"], ref["c"]) == (i, a, b, c)
        agree_original += agrees(ref["fused"], rne)
    assert agree_original == len(oracle)
    print(f"SoftFloat RNE agrees with initial fixture: {agree_original}/{len(oracle)}", file=sys.stderr)

    groups = [tuple(case_groups(ref)) for ref in oracle]
    matcher = [
        "fused", "split", "f32_then_f16", "fused_input_flush", "fused_output_flush",
        "fused_both_flush", "split_both_flush",
    ]
    results = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    results.writerow(["adapter", "wave", "variant", "group", "count", *matcher, "zero_sign_diff"])
    checked = 0
    for adapter, waves in (("radeon", (32, 64)), ("nvidia", (32,)), ("nvidia-explicit-denorm", (32,))):
        path = args.results / f"d3d12-{adapter}.tsv"
        if not path.is_file():
            continue
        checked += 1
        by_variant = defaultdict(list)
        for row in rows(path):
            variant = (int(row["wave"]), row["variant"])
            index = int(row["case"])
            ref = oracle[index]
            assert all(int(row[k], 16) == ref[k] for k in ("a", "b", "c"))
            sample = by_variant[variant]
            assert len(sample) == index
            actual = int(row["actual"], 16)
            assert 0 <= actual <= 0xFFFF
            sample.append(actual)
        expected = {(w, v) for w in waves for v in ("mad", "precise-mad", "precise-separate")}
        assert set(by_variant) == expected
        for (wave, variant), sample in sorted(by_variant.items()):
            assert len(sample) == len(oracle)
            categorized = defaultdict(list)
            for index, (actual, subset) in enumerate(zip(sample, groups, strict=True)):
                for category in subset:
                    categorized[category].append((oracle[index], actual))
            for category, entries in sorted(categorized.items()):
                counts = [sum(agrees(ref[m], actual) for ref, actual in entries) for m in matcher]
                zero_sign = sum((ref["fused"] ^ actual) == 0x8000 and (actual & 0x7FFF) == 0
                                for ref, actual in entries)
                results.writerow([adapter, wave, variant, category, len(entries), *counts, zero_sign])
    assert checked, f"No readback TSV files in {args.results}"


if __name__ == "__main__":
    main()
