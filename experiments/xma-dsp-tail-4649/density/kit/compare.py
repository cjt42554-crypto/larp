"""Run a prepared pair with the original DSP benchmark collector."""

import argparse
import csv
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

HEAD = "f21a0d60205695cc03ee99715e7e8bba13082cec"
COMPARISONS = {("paired-split", "single-split"), ("single-split", "single-wrapped")}
PARITY_TEST = "modules::dsp::convolution::density_probe::dense_accumulation_is_bit_exact"
DEFAULT_CASES = ((1024, 1, 75), (1024, 4, 75))


def test_case(text):
    try:
        parts, stride, blocks = map(int, text.split(":"))
    except ValueError:
        raise argparse.ArgumentTypeError("expected PARTITIONS:STRIDE:BLOCKS") from None
    if parts < 2 or stride not in (1, 4) or blocks < 1:
        raise argparse.ArgumentTypeError("expected at least two partitions, stride 1 or 4, and blocks > 0")
    return parts, stride, blocks


def load_collector(path):
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("frozen_dsp_runner", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compare(args):
    cases = args.case or DEFAULT_CASES
    if len({(parts, stride) for parts, stride, _ in cases}) != len(cases):
        raise ValueError("each partition count and stride can appear once per result directory")
    projects = [json.loads(path.read_text()) for path in (args.control_source, args.candidate_source)]
    roles = tuple(project["arm"] for project in projects)
    if roles not in COMPARISONS or any(project["base"] != HEAD for project in projects):
        raise ValueError("use paired-split to single-split, or single-split to single-wrapped")
    for field in ("profile_source", "parity_test_sha256", "harness_sha256"):
        if projects[0][field] != projects[1][field]:
            raise ValueError(f"source receipts disagree on {field}")
    runner_hash = sha256(args.collector)
    if projects[0]["harness_sha256"]["run.py"] != runner_hash:
        raise ValueError("collector differs from the frozen run.py in the source receipts")
    collector = load_collector(args.collector)
    collector.CASES = cases
    if args.cpu is not None:
        if not hasattr(os, "sched_setaffinity"):
            raise ValueError("set CPU affinity externally on this platform")
        os.sched_setaffinity(0, {args.cpu})
    if hasattr(os, "sched_getaffinity") and len(os.sched_getaffinity(0)) != 1:
        raise ValueError("use one logical CPU for both arms of every pair")
    args.out.mkdir(parents=True, exist_ok=True)
    binary_paths = {
        "main": args.control_bin.resolve(strict=True),
        "pr4649": args.candidate_bin.resolve(strict=True),
        "main-tests": args.control_tests.resolve(strict=True),
        "pr4649-tests": args.candidate_tests.resolve(strict=True),
    }

    def execute(_args, label, *parameters):
        env = {**os.environ, "LARP_DSP_REVERB": "1"}
        return subprocess.check_output(
            [*args.launcher, str(binary_paths[label]), *map(str, parameters)], env=env, text=True,
        )

    collector.execute = execute
    for alias in ("main-tests", "pr4649-tests"):
        # Enforce that the expected parity test actually ran on the SIMD path.
        output = execute(args, alias, PARITY_TEST, "--exact", "--nocapture", "--test-threads=1")
        if "dense parity: 103 ring layouts, 210944 bit-exact components" not in output:
            raise ValueError(f"missing dense parity witness in {alias}")
        print(output, end="", flush=True)
    collector.correctness(args)
    with (args.out / "numerics.tsv").open(encoding="utf-8", newline="") as table:
        rows = list(csv.DictReader(table, delimiter="\t"))
    results = {alias: [tuple(value for name, value in row.items() if name != "variant")
                       for row in rows if row["variant"] == alias] for alias in ("main", "pr4649")}
    if len(results["main"]) != 16 or results["main"] != results["pr4649"]:
        raise ValueError("paired builds differ in reported deterministic numerical metrics")
    host = collector.metadata()
    sibling_cpus = {
        f"cpu{cpu}" for cpu in (host["thread_siblings"] or "").split(",") if cpu
    }
    before = collector.cpu_readings(sibling_cpus)
    collector.benchmark(args)
    after = collector.cpu_readings(sibling_cpus)
    busy = {
        cpu: round(100 * (1 - (after[cpu][1] - idle) / (after[cpu][0] - known)), 2)
        for cpu, (known, idle) in before.items() if after[cpu][0] > known
    }
    receipt = {
        "aliases": dict(zip(("main", "pr4649"), roles)),
        "source_projects": projects,
        "binary_sha256": {label: sha256(path) for label, path in binary_paths.items()},
        "collector_sha256": runner_hash,
        "host": host,
        "bench_cpu_busy_percent": busy,
        "rounds": args.rounds,
    }
    (args.out / "comparison.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("collector", type=Path, help="frozen-run.py made by prepare.py")
    parser.add_argument("out", type=Path)
    for role in ("control", "candidate"):
        for artifact in ("source", "bin", "tests"):
            parser.add_argument(f"--{role}-{artifact}", required=True, type=Path)
    parser.add_argument("--cpu", type=int, help="restrict the experiment to a chosen CPU on Linux")
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--case", type=test_case, action="append", help="choose PARTITIONS:STRIDE:BLOCKS")
    parser.add_argument("--launcher", action="append", default=[], help="process prefix, one token per option")
    args = parser.parse_args()
    if args.rounds < 2 or args.rounds % 2:
        parser.error("--rounds requires a positive even number for balanced launch order")
    try:
        compare(args)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"comparison failed: {error}\n")


if __name__ == "__main__":
    main()
