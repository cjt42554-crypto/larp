"""Run warmed baseline and candidate translations in alternating paired batches."""

import argparse
from contextlib import ExitStack
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import statistics
import subprocess


CASES = [
    ("nvidia32", 0, name) for name in (
        "scalar-int", "float-alu", "mixed-diamond", "mixed-loop", "half-mode-join", "med3-runtime", "unused-mode-write", "mixed-long-straight-line",
        "med3-unknown", "med3-off", "med3-on", "med3-on-clamp", "med3-off-clamp",
        "med3-on-omod", "med3-mode-join", "med3-bound-unknown", "med3-bound-on",
    )
] + [
    ("nvidia32", 4, name) for name in (
        "med3-unknown", "med3-off", "med3-on", "med3-on-clamp", "med3-off-clamp",
        "med3-bound-unknown", "med3-bound-on",
    )
] + [
    ("amd64", 0, name) for name in (
        "scalar-int", "mixed-diamond", "mixed-loop", "half-mode-join",
        "med3-unknown", "med3-off", "med3-on", "med3-on-clamp", "med3-runtime",
    )
]


def receive(process, prefix):
    line = process.stdout.readline().strip()
    if not line.startswith(prefix):
        details = process.stderr.read() if process.poll() is not None or not line else ""
        raise RuntimeError(f"expected {prefix!r} from {process.args!r}, got {line!r}\n{details}")
    return line


def request(process, command, prefix):
    print(command, file=process.stdin, flush=True)
    return receive(process, prefix)


def worker(stack, root, run, label, compiler, case, profile, mask):
    program = root / f"target-{compiler}/release/med3_compile_cost"
    binary = run / f"{label}.dxil"
    env = os.environ.copy()
    env["LARP_HOST_FLOAT"] = str(mask)
    env.pop("LARP_SHADER_OPT", None)
    process = stack.enter_context(subprocess.Popen(
        [program, case, profile, str(mask), binary],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        text=True,
    ))
    _, bytes_reported, guest_bytes = receive(process, "READY\t").split("\t")
    data = binary.read_bytes()
    assert len(data) == int(bytes_reported)
    return process, data, int(guest_bytes)


def percentile(values, fraction):
    rank = fraction * (len(values) - 1)
    lower = int(rank)
    sorted_values = sorted(values)
    value = sorted_values[lower]
    return value if rank == lower else value + (rank - lower) * (sorted_values[lower + 1] - value)


def record_case(root, data, timings, summary, profile, mask, case, pairs, count, comparison):
    run = data / f"{profile}-{mask}-{case}"
    run.mkdir()
    with ExitStack() as stack:
        base, base_dxil, guest = worker(stack, root, run, "baseline", "baseline", case, profile, mask)
        fixed, fixed_dxil, patched_guest = worker(stack, root, run, "fixed", comparison, case, profile, mask)
        assert guest == patched_guest
        samples = []
        try:
            for _ in range(4):
                request(base, count, "TIME\t")
                request(fixed, count, "TIME\t")
            for pair in range(pairs):
                jobs = (("baseline", base), ("fixed", fixed))
                if pair % 2:
                    jobs = jobs[::-1]
                elapsed = {}
                for variant, process in jobs:
                    response = request(process, count, "TIME\t")
                    elapsed[variant] = int(response.split("\t")[1])
                before, after = elapsed["baseline"], elapsed["fixed"]
                timings.writerow([profile, mask, case, pair, jobs[0][0], count, before, after])
                samples.append((before, after))
            assert request(base, "check", "IDENTICAL") == "IDENTICAL"
            assert request(fixed, "check", "IDENTICAL") == "IDENTICAL"
        finally:
            base.stdin.close()
            fixed.stdin.close()
        assert base.wait() == fixed.wait() == 0
    baseline_us = statistics.median(t[0] for t in samples) / count / 1000
    fixed_us = statistics.median(t[1] for t in samples) / count / 1000
    paired_pct = [100 * (after / before - 1) for before, after in samples]
    median = statistics.median(paired_pct)
    summary.writerow([
        profile, mask, case, guest, len(base_dxil), len(fixed_dxil),
        sha256(base_dxil).hexdigest(), sha256(fixed_dxil).hexdigest(),
        int(base_dxil == fixed_dxil), pairs, count,
        f"{baseline_us:.6f}", f"{fixed_us:.6f}", f"{median:.5f}",
        f"{percentile(paired_pct, 0.10):.5f}", f"{percentile(paired_pct, 0.90):.5f}",
    ])
    print(
        f"{profile} mask={mask} {case}: {baseline_us:.3f} vs {fixed_us:.3f} us, "
        f"{median:+.2f}% paired, DXIL {len(base_dxil)} -> {len(fixed_dxil)} bytes",
        flush=True,
    )


def main():
    root = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cpu", type=int, required=True)
    p.add_argument("--pairs", type=int, default=64)
    p.add_argument("--batch", type=int, default=1024)
    p.add_argument("--results", type=Path, default=root / "results")
    p.add_argument("--match", default=".*", help="regex applied to host-mask-shader")
    p.add_argument("--compare-to", choices=["fixed", "baseline"], default="fixed")
    args = p.parse_args()
    if args.pairs < 2 or args.batch < 1:
        p.error("provide at least two pairs and a positive batch size")
    os.sched_setaffinity(0, {args.cpu})
    args.results.mkdir(parents=True)
    meta = {
        "cpu_affinity": sorted(os.sched_getaffinity(0)),
        "pairs": args.pairs,
        "batch": args.batch,
        "comparison_executable": args.compare_to,
        "timing": "in-process elapsed wall time, warm sequential baseline/fixed pairs",
    }
    (args.results / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    with (args.results / "pairs.tsv").open("w") as raw, (args.results / "summary.tsv").open("w") as report:
        timings = csv.writer(raw, delimiter="\t", lineterminator="\n")
        summary = csv.writer(report, delimiter="\t", lineterminator="\n")
        timings.writerow(["host_profile", "float_mask", "case", "pair", "first", "batch", "baseline_ns", "fixed_ns"])
        summary.writerow([
            "host_profile", "float_mask", "case", "guest_bytes", "baseline_bytes", "fixed_bytes",
            "baseline_sha256", "fixed_sha256", "byte_identical", "pairs", "batch",
            "baseline_median_us", "fixed_median_us", "paired_median_pct", "paired_p10_pct", "paired_p90_pct",
        ])
        selected = [entry for entry in CASES if re.fullmatch(args.match, "-".join(map(str, entry)))]
        assert selected, "select at least one benchmark case"
        for profile, mask, case in selected:
            record_case(root, args.results, timings, summary, profile, mask, case, args.pairs, args.batch,
                        args.compare_to)
            raw.flush()
            report.flush()


if __name__ == "__main__":
    main()
