#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Pair fresh-process and in-process GFX10 translation timings."""

import argparse
import csv
import os
from pathlib import Path
from statistics import median, quantiles
import subprocess


HERE = Path(__file__).resolve().parent
FIXTURES = {"fmac4": 4, "fma16": 16, "mixed8": 4, "unfused": 0, "integer": 0}
VARIANTS = ("base", "candidate")


def run(binary, case, repeats, environment, output=None):
    args = [binary, case, str(repeats)]
    if output is not None:
        args.append(output)
    result = subprocess.run(args, check=True, text=True, capture_output=True, env=environment)
    name, first, loops, warm_ns, size, digest = result.stdout.strip().split("\t")
    assert name == case and int(loops) == repeats
    return int(first), int(warm_ns), int(size), digest


def tsv(path):
    return csv.writer(path, delimiter="\t", lineterminator="\n")


def stats(pairs, index, unit):
    base = [row["base"][index] / unit for _, row in pairs]
    candidate = [row["candidate"][index] / unit for _, row in pairs]
    ratios = [(b / a - 1) * 100 for a, b in zip(base, candidate, strict=True)]
    p10, *_, p90 = quantiles(ratios, n=10, method="inclusive")
    ab, ba = (median(ratio for ratio, (order, _) in zip(ratios, pairs, strict=True) if order == wanted)
              for wanted in ("AB", "BA"))
    return [median(base), median(candidate), median(ratios), p10, p90, ab, ba]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=HERE / "runs/base/target/release/f32_cost")
    parser.add_argument("--candidate", type=Path, default=HERE / "runs/candidate/target/release/f32_cost")
    parser.add_argument("--output", type=Path, default=HERE / "results")
    parser.add_argument("--pairs", type=int, default=24)
    parser.add_argument("--repeats", type=int, default=128)
    parser.add_argument("--cpu", type=int)
    args = parser.parse_args()
    assert args.pairs >= 4 and args.pairs % 2 == 0 and args.repeats > 0
    cpu = args.cpu if args.cpu is not None else max(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpu})
    environment = {key: value for key, value in os.environ.items() if not key.startswith("LARP_")}
    args.output.mkdir(parents=True, exist_ok=True)
    for variant in VARIANTS:
        (args.output / variant).mkdir(exist_ok=True)
    binaries = {"base": args.base.resolve(), "candidate": args.candidate.resolve()}

    with (args.output / "pairs.tsv").open("w", newline="", encoding="utf-8") as raw, \
         (args.output / "summary.tsv").open("w", newline="", encoding="utf-8") as summary:
        timing = tsv(raw)
        timing.writerow(["fixture", "pair", "order", "cpu", "repeats", "base_cold_ns", "candidate_cold_ns",
                         "base_warm_ns", "candidate_warm_ns", "base_bytes", "candidate_bytes",
                         "base_blake3", "candidate_blake3"])
        aggregate = tsv(summary)
        aggregate.writerow(["fixture", "expected_precise_calls", "base_bytes", "candidate_bytes",
                            "phase", "base_median_us", "candidate_median_us", "paired_median_pct",
                            "paired_p10_pct", "paired_p90_pct", "ab_median_pct", "ba_median_pct"])

        for case, precise in FIXTURES.items():
            baseline = {variant: run(binaries[variant], case, 1, environment,
                                     args.output / variant / f"{case}.dxil") for variant in VARIANTS}
            pairs = []
            for sample in range(args.pairs):
                order = "AB" if sample % 2 == 0 else "BA"
                sequence = VARIANTS if order == "AB" else VARIANTS[::-1]
                observed = {variant: run(binaries[variant], case, args.repeats, environment) for variant in sequence}
                a, b = (observed[variant] for variant in VARIANTS)
                assert all(observed[variant][2:] == baseline[variant][2:] for variant in VARIANTS)
                timing.writerow([case, sample, order, cpu, args.repeats, a[0], b[0], a[1], b[1], a[2], b[2], a[3], b[3]])
                pairs.append((order, observed))
            sizes = [baseline[variant][2] for variant in VARIANTS]
            for phase, index, unit in (("cold", 0, 1000), ("warm", 1, args.repeats * 1000)):
                values = stats(pairs, index, unit)
                aggregate.writerow([case, precise, *sizes, phase, *(f"{value:.3f}" for value in values)])
            raw.flush()
            summary.flush()
            print(f"{case}: {args.pairs} AB/BA pairs on CPU {cpu}, output sizes {sizes}", flush=True)


if __name__ == "__main__":
    main()
