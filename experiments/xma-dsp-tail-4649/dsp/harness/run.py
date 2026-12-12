"""Run synthetic DSP checks and alternating paired process benchmarks."""

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess

# Stride 1 is dense. Stride 4 drops every fourth IR partition.
CASES = (
    (1, 1, 2500),
    (8, 1, 1800),
    (32, 1, 1000),
    (64, 1, 650),
    (257, 1, 340),
    (257, 4, 340),
    (1024, 1, 75),
    (1024, 4, 75),
    (6000, 1, 32),
    (6000, 4, 32),
)
VARIANTS = ("main", "pr4649")


def table(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as file:
        csv.writer(file, delimiter="\t", lineterminator="\n").writerows([header, *rows])


def verify_binaries(args, receipt):
    for variant in VARIANTS:
        for test in ("", "-tests"):
            name = variant + test + args.suffix
            actual = hashlib.sha256((args.bin / name).read_bytes()).hexdigest()
            expected = receipt["variants"][variant]["binary_sha256"][name]
            if actual != expected:
                raise SystemExit(f"binary hash mismatch: {name}")


def execute(args, binary, *parameters):
    command = [*args.launcher, str(args.bin / (binary + args.suffix)), *map(str, parameters)]
    env = {**os.environ, "LARP_DSP_REVERB": "1"}
    return subprocess.check_output(command, env=env, text=True)


def correctness(args):
    all_rows = []
    unit_summary = []
    for variant in VARIANTS:
        print(f"Checking {variant}", flush=True)
        unit = execute(args, f"{variant}-tests", "--test-threads=1")
        result, = (line for line in unit.splitlines() if line.startswith("test result:"))
        print(f"{variant}: {result}", flush=True)
        unit_summary.append(f"{variant}: {result}")
        lines = execute(args, variant, "check").splitlines()
        header, *rows = csv.reader(lines, delimiter="\t")
        all_rows.extend((variant, *row) for row in rows)
    table(args.out / "numerics.tsv", ("variant", *header), all_rows)
    (args.out / "unit-tests.txt").write_text("\n".join(unit_summary) + "\n", encoding="utf-8")


def benchmark(args):
    raw = []
    summary = []
    for case, (partitions, stride, iterations) in enumerate(CASES):
        main_us = []
        pr_us = []
        ratios = []
        for round_number in range(1, args.rounds + 1):
            order = VARIANTS if (round_number + case) % 2 == 1 else VARIANTS[::-1]
            sample = {}
            for position, variant in enumerate(order, start=1):
                elapsed, observed_iterations, active = map(
                    int, execute(args, variant, "bench", partitions, stride, iterations).split(),
                )
                assert elapsed > 0 and observed_iterations == iterations
                expected_active = partitions if stride == 1 else partitions - (partitions + 3) // 4
                assert active == expected_active
                sample[variant] = elapsed / iterations / 1000
                raw.append((
                    partitions, stride, active, round_number, position, variant, iterations, elapsed,
                ))
            main_us.append(sample["main"])
            pr_us.append(sample["pr4649"])
            ratios.append(main_us[-1] / pr_us[-1])
        m, p, ratio = map(statistics.median, (main_us, pr_us, ratios))
        summary.append((
            partitions, stride, active, args.rounds, f"{m:.5f}", f"{p:.5f}", f"{ratio:.5f}",
            f"{min(ratios):.5f}", f"{max(ratios):.5f}", f"{100 * (1 - 1 / ratio):.2f}",
        ))
        print(
            f"{partitions:4d} partitions, {active:4d} active: "
            f"main {m:.3f} us, PR {p:.3f} us, {ratio:.3f}x paired", flush=True,
        )
    table(args.out / "timing.tsv", (
        "partitions", "stride", "active", "round", "position", "variant", "blocks", "elapsed_ns",
    ), raw)
    table(args.out / "timing-summary.tsv", (
        "partitions", "stride", "active", "rounds", "main_median_us", "pr_median_us",
        "paired_median_speedup", "min_pair_speedup", "max_pair_speedup", "paired_time_reduction_pct",
    ), summary)


def cpu_readings(cpus):
    source = Path("/proc/stat")
    if not source.is_file():
        return {}
    readings = {}
    for row in source.read_text().splitlines():
        label, *values = row.split()
        if label in cpus:
            values = list(map(int, values[:8]))
            readings[label] = (sum(values), values[3] + values[4])
    return readings


def metadata():
    cpu_info = Path("/proc/cpuinfo")
    cpu = platform.processor()
    if cpu_info.is_file():
        cpu = next((
            line.split(":", 1)[1].strip() for line in cpu_info.read_text().splitlines()
            if line.startswith("model name")
        ), cpu)
    affinity = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None
    siblings = None
    if affinity and len(affinity) == 1:
        topology = Path(f"/sys/devices/system/cpu/cpu{affinity[0]}/topology/thread_siblings_list")
        if topology.is_file():
            siblings = topology.read_text().strip()
    return {
        "os": platform.system(),
        "kernel": platform.release(),
        "arch": platform.machine(),
        "cpu": cpu,
        "affinity": affinity,
        "thread_siblings": siblings,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bin", type=Path, help="directory produced by build.py")
    parser.add_argument("out", type=Path, help="result directory")
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--cpu", type=int, help="restrict this runner and both children on Linux")
    parser.add_argument("--mode", choices=("all", "check", "bench"), default="all")
    parser.add_argument("--suffix", default=".exe" if os.name == "nt" else "")
    parser.add_argument("--launcher", action="append", default=[], help="command prefix, one token each")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    if args.cpu is not None:
        if not hasattr(os, "sched_setaffinity"):
            parser.error("--cpu requires Linux. Set process affinity before starting the runner.")
        os.sched_setaffinity(0, {args.cpu})
    args.bin = args.bin.resolve(strict=True)
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = json.loads((args.bin / "build.json").read_text())
    verify_binaries(args, receipt)
    results = {"host": metadata(), "build": receipt}
    if args.mode in ("all", "check"):
        correctness(args)
    if args.mode in ("all", "bench"):
        cpus = {f"cpu{cpu}" for cpu in (results["host"]["thread_siblings"] or "").split(",") if cpu}
        before = cpu_readings(cpus)
        benchmark(args)
        after = cpu_readings(cpus)
        results["bench_cpu_busy_percent"] = {
            cpu: round(100 * (1 - (after[cpu][1] - idle) / (after[cpu][0] - total)), 2)
            for cpu, (total, idle) in before.items() if after[cpu][0] > total
        }
    (args.out / f"run-{args.mode}.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
