#!/usr/bin/env python3
"""Collect and check matched CPU-time batches of real SDL virtual controllers."""

import argparse
from collections import defaultdict
import csv
import os
from pathlib import Path
from statistics import median, quantiles
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
TEST = "sdl::virtual_sdl::cpu::connected_pads_cpu_ticks"
FIELDS = ("pair", "order", "position", "cpu", "role", "pads", "ticks", "warmup", "elapsed_ns", "check_ticks",
          "sdl_enumerations", "sdl_updates", "sdl_button_reads", "sdl_axis_reads", "checked_transitions", "enum_elapsed_ns")


def trial(role, pads, ticks, cpu):
    env = dict(os.environ, SDL_BENCH_PADS=str(pads), SDL_BENCH_TICKS=str(ticks))
    command = ["taskset", "--cpu-list", str(cpu), "bash", str(ROOT / "isolate.sh"), str(ROOT / f"probe-timing-{role}"),
               "--exact", TEST, "--ignored", "--test-threads=1", "--nocapture"]
    result = subprocess.run(command, env=env, text=True, capture_output=True, timeout=60)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    lines = [line.split("\t")[1:] for line in result.stdout.splitlines() if line.startswith("CPU\t")]
    assert len(lines) == 1 and "SDL 3.4.2" in result.stdout
    return lines[0]


def capture(raw, pairs, ticks, cpu):
    assert pairs >= 4 and pairs % 2 == 0 and ticks >= 4096 and ticks % 8 == 0
    assert cpu in os.sched_getaffinity(0)
    with raw.open("w", newline="") as file:
        writer = csv.writer(file, delimiter="\t", lineterminator="\n")
        writer.writerow(FIELDS)
        for pads in (1, 4):
            for pair in range(pairs):
                order = "AB" if pair % 2 == 0 else "BA"
                roles = ("base", "head") if order == "AB" else ("head", "base")
                for i, role in enumerate(roles):
                    values = trial(role, pads, ticks, cpu)
                    assert tuple(values[:3]) == (role, str(pads), str(ticks))
                    writer.writerow((pair + 1, order, i, cpu, *values))
                file.flush()


def analyze(raw, output):
    matrix = defaultdict(lambda: defaultdict(dict))
    settings = set()
    with raw.open(newline="") as file:
        reader = csv.DictReader(file, delimiter="\t")
        assert tuple(reader.fieldnames) == FIELDS
        for row in reader:
            role, order = row["role"], row["order"]
            pads, pair, i, cpu = (int(row[key]) for key in ("pads", "pair", "position", "cpu"))
            ticks, warmup, elapsed, check = (int(row[key]) for key in ("ticks", "warmup", "elapsed_ns", "check_ticks"))
            scans, updates, buttons, axes, transitions = (int(row[key]) for key in FIELDS[-6:-1])
            assert (role, order) in (("base", "AB"), ("base", "BA"), ("head", "AB"), ("head", "BA"))
            assert i == int((role == "head") == (order == "AB"))
            assert ticks >= 4096 and ticks % 8 == 0 and elapsed > 0
            assert check == updates == 2048 and warmup == 8192
            assert scans == (check if role == "base" else check // 8)
            assert buttons == check * pads * 15 and axes == check * pads * 6
            enum_elapsed = int(row["enum_elapsed_ns"])
            assert enum_elapsed > 0
            assert transitions == 8 * ((pads + 1) // 2)
            assert role not in matrix[pads][pair]
            matrix[pads][pair][role] = (order, elapsed / ticks, enum_elapsed / ticks)
            settings.add((cpu, ticks))
    assert set(matrix) == {1, 4} and len(settings) == 1
    writer = csv.writer(output, delimiter="\t", lineterminator="\n")
    writer.writerow(("pads", "pairs", "base_ns_per_tick", "head_ns_per_tick", "median_paired_pct",
                     "q1_pct", "q3_pct", "ab_median_pct", "ba_median_pct", "base_ns_per_scan", "head_ns_per_scan"))
    for pads in sorted(matrix):
        captures = matrix[pads]
        count = len(captures)
        assert count >= 4 and count % 2 == 0 and set(captures) == set(range(1, count + 1))
        a, b, per_order = [], [], defaultdict(list)
        enum_base, enum_head = [], []
        for pairs in captures.values():
            assert set(pairs) == {"base", "head"}
            order, old, old_scan = pairs["base"]
            assert order == pairs["head"][0]
            new, new_scan = pairs["head"][1:]
            enum_base.append(old_scan)
            enum_head.append(new_scan)
            a.append(old)
            b.append(new)
            per_order[order].append(100 * (new / old - 1))
        assert len(per_order["AB"]) == len(per_order["BA"]) == count // 2
        changes = per_order["AB"] + per_order["BA"]
        q1, _, q3 = quantiles(changes, n=4, method="inclusive")
        writer.writerow((pads, count, f"{median(a):.3f}", f"{median(b):.3f}",
                         *(f"{x:+.3f}" for x in (median(changes), q1, q3, median(per_order["AB"]), median(per_order["BA"]))),
                         f"{median(enum_base):.3f}", f"{median(enum_head):.3f}"))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_subparsers(dest="mode", required=True)
    run = modes.add_parser("capture")
    run.add_argument("--raw", type=Path, default=ROOT / "cpu-samples.tsv")
    run.add_argument("--summary", type=Path, default=ROOT / "cpu-summary.tsv")
    run.add_argument("--pairs", type=int, default=24)
    run.add_argument("--ticks", type=int, default=65536)
    run.add_argument("--cpu", type=int, default=max(os.sched_getaffinity(0)))
    saved = modes.add_parser("summarize")
    saved.add_argument("raw", type=Path)
    args = cli.parse_args()
    if args.mode == "capture":
        capture(args.raw, args.pairs, args.ticks, args.cpu)
        with args.summary.open("w", newline="") as result:
            analyze(args.raw, result)
    analyze(args.raw, sys.stdout)


if __name__ == "__main__":
    main()
