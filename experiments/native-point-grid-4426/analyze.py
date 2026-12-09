#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare exact binary32 normalized coordinates to fixed-grid sampler models."""

import argparse
from collections import Counter, defaultdict
import csv
from fractions import Fraction
from pathlib import Path
import struct


def number(bits):
    return Fraction.from_float(struct.unpack("<f", bytes.fromhex(bits)[::-1])[0])


def floor(value):
    return value.numerator // value.denominator


def models(x, width, linear):
    half = Fraction(1, 2)
    if linear:
        scaled = x * 256
        return {
            "truncate": Fraction(floor(scaled), 256) - half,
            "n.6-even": Fraction(round(x * 64), 64) - half,
            "n.8-even": Fraction(round(scaled), 256) - half,
            "n.8-half-up": Fraction(floor(scaled + half), 256) - half,
        }
    return {
        "truncate": floor(x) % width,
        "n.6-even": (round(x * 64) // 64) % width,
        "n.8-even": (round(x * 256) // 256) % width,
        "n.8-half-up": (floor(x * 256 + half) // 256) % width,
    }


def check_words(row):
    group = row["group"]
    w0, w1, w2, w3 = (int(row[f"w{i}"], 16) for i in range(4))
    assert w3 == 0
    assert w0 & ~(1 << 27) == (0x90 if group.endswith("repeat-negative") else 0x92)
    assert w0 >> 27 & 1 == int(row["trunc"])
    assert w1 & 0xfff == int(row["min_mip"]) * 256
    assert w1 >> 12 & 0xfff == int(row["max_mip"]) * 256
    assert w2 >> 26 & 3 == int(row["mip_filter"])
    assert w2 >> 20 & 0xf == (5 if group.endswith("spatial-linear") else 0)
    assert w2 & 0x3fff == int(row["bias_over_256"]) & 0x3fff


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("readbacks", type=Path)
    args.add_argument("--out", type=Path, required=True)
    opts = args.parse_args()
    opts.out.mkdir(parents=True, exist_ok=True)
    with opts.readbacks.open() as file:
        raw = list(csv.DictReader(file, delimiter="\t"))
    stats = defaultdict(Counter)
    indexed = {}

    with (opts.out / "witnesses.tsv").open("w", newline="") as file:
        writer = csv.writer(file, delimiter="\t", lineterminator="\n")
        writer.writerow(("group", "case", "width", "edge", "trunc", "u_bits", "u_times_width",
                         "observed", "truncate", "n.6-even", "n.8-even", "n.8-half-up"))
        for row in raw:
            group, case = row["group"], row["case"]
            w, n, truncate = (int(row[k]) for k in ("width", "edge", "trunc"))
            key = (group, n, case, truncate)
            assert key not in indexed, key
            assert row["hip_sample"] == row["native_hip_sampler"], key
            check_words(row)
            x = number(row["u"]) * w
            assert float(x) == float(row["scaled_u"]), key
            value = number(row["native_fixture_sampler"])
            indexed[key] = value
            # Single-level fixtures only. A successful mip probe is raw data
            # with mip tags and needs a different reference from these models.
            if not group.startswith(("width32", "width20")):
                continue
            linear = group.endswith("spatial-linear")
            refs = models(x, w, linear)
            counts = stats[(group, truncate)]
            counts["rows"] += 1
            for label, expected in refs.items():
                counts[label] += value == expected
            assert value == refs["truncate" if truncate else "n.8-even"], key
            if linear or (n in (5, 10) and case.startswith(("midpoint", "fine-midpoint", "requested-"))):
                writer.writerow((group, case, w, n, truncate, row["u"], str(x), str(value),
                                 *(str(v) for v in refs.values())))

    for (group, edge, case, truncate), value in indexed.items():
        if group.endswith("-point-mip"):
            assert indexed[group.removesuffix("-point-mip"), edge, case, truncate] == value

    with (opts.out / "model-counts.tsv").open("w", newline="") as file:
        writer = csv.writer(file, delimiter="\t", lineterminator="\n")
        names = ("rows", "truncate", "n.6-even", "n.8-even", "n.8-half-up")
        writer.writerow(("group", "trunc", *names))
        for key, counts in sorted(stats.items()):
            writer.writerow((*key, *(counts[name] for name in names)))
    print(f"{len(raw)} samples checked against the matching public HIP instruction")
    for truncate in (0, 1):
        counts = sum((v for (name, t), v in stats.items() if t == truncate and not name.endswith("spatial-linear")),
                     Counter())
        print(f"point bit27={truncate}: {dict(counts)}")


if __name__ == "__main__":
    main()
