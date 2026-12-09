"""Check production FP16 guest outputs against the SoftFloat references."""

import argparse
import csv
from pathlib import Path
import re
import struct
import sys


OPS = ("v_fma_f16", "v_fmac_f16", "v_pk_fma_f16")


def agrees(got, expected):
    return got == expected or (got & 0x7fff) > 0x7c00 and (expected & 0x7fff) > 0x7c00


def read_oracle(path):
    with path.open(newline="") as source:
        return [
            {key: int(value, 10 if key == "case" else 16) for key, value in row.items()}
            for row in csv.DictReader(source, delimiter="\t")
        ]


def partner(index, oracle):
    return (index + len(oracle) // 2) % len(oracle)


def check_file(path, op, oracle, lanes, uniform):
    packed = op == "v_pk_fma_f16"
    data = struct.iter_unpack("<I", path.read_bytes())
    matches = dict.fromkeys(["fused", "split", "fused_both_flush", "preserved_high"], 0)
    wrong_inputs = set()
    count = 0
    for offset, (word,) in enumerate(data):
        index, lane = divmod(offset, lanes)
        other = partner(index, oracle)
        lo, hi = (other, index) if lane % 2 else (index, other)
        cells = ((word & 0xffff, lo), ((word >> 16) & 0xffff, hi))
        for half, (actual, case) in enumerate(cells):
            if half and not packed:
                matches["preserved_high"] += actual == (0 if uniform else oracle[case]["c"])
                continue
            for model in ("fused", "split", "fused_both_flush"):
                matches[model] += agrees(actual, oracle[case][model])
            if not agrees(actual, oracle[case]["fused"]):
                wrong_inputs.add(case)
        count += 1
    assert count == lanes * len(oracle)
    return count * (2 if packed else 1), 0 if packed else count, *matches.values(), len(wrong_inputs)


def main():
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--oracle", type=Path, default=here / "oracle.tsv")
    p.add_argument("--results", type=Path, default=here / "results")
    args = p.parse_args()
    oracle = read_oracle(args.oracle)
    assert len(oracle) == 3305
    out = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    out.writerow([
        "run", "opcode", "arithmetic_checks", "preserved_high_checks", "fused",
        "split", "fused_both_flush", "preserved_high", "distinct_fused_reference_mismatches",
    ])
    matches = re.compile(r"(baseline|marked)-(radeon|nvidia)-wave(32|64)(-uniform)?")
    for directory in sorted(args.results.iterdir()):
        parts = matches.fullmatch(directory.name)
        if not parts:
            continue
        uniform = parts[4] is not None
        lanes = 1 if uniform else int(parts[3])
        for op in OPS:
            suffix = "-uniform-rne" if uniform else "-rne"
            checked = check_file(directory / f"{op}{suffix}.bin", op, oracle, lanes, uniform)
            out.writerow([directory.name, op, *checked])


if __name__ == "__main__":
    main()
