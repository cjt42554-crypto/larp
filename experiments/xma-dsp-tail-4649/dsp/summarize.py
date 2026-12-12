"""Independently audit the #4649 timing, numeric checks, and build receipts."""

import argparse
import csv
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import re
from statistics import median, quantiles
import subprocess

ROOT = Path(__file__).resolve().parent
PINS = {
    "main": "6bf24d1fb2da9621ddd9af4710727e5f2d2781ae",
    "pr4649": "f21a0d60205695cc03ee99715e7e8bba13082cec",
}
ARMS = tuple(PINS)
PROFILE = 'debug = "line-tables-only"\nlto = "thin"'
HARNESS_FILES = ("build.py", "main.rs", "prime.rs", "probe.rs", "run.py")
DSP_FILES = {
    "Cargo.toml",
    "crates/larp-hle/src/modules/dsp.rs",
    "crates/larp-hle/src/modules/dsp/convolution.rs",
    "crates/larp-hle/src/modules/dsp/fft.rs",
}
CASES = {
    (1, 1): 2500,
    (8, 1): 1800,
    (32, 1): 1000,
    (64, 1): 650,
    (257, 1): 340,
    (257, 4): 340,
    (1024, 1): 75,
    (1024, 4): 75,
    (6000, 1): 32,
    (6000, 4): 32,
}
STREAM_CASES = ((1, 1), (2, 4), (13, 1), (64, 1), (257, 4), (5, 0))
PEAK_LIMIT = Decimal("5e-5")
RMS_LIMIT = Decimal("2e-5")
RUNS = {
    "linux-11": ("replication/linux-11", "host", 11, 10),
    "linux-29": ("replication/linux-29", "host", 29, 10),
    "wine-11": ("replication/wine-11", "x86_64-pc-windows-gnu", 11, 10),
    "wine-29": ("replication/wine-29", "x86_64-pc-windows-gnu", 29, 10),
    "pilot-18": ("pilot", "host", 18, 7),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_table(path):
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t"))


def write_table(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def receipt(path):
    return json.loads(path.read_text(encoding="utf-8"))


def active_partitions(parts, stride):
    if stride == 0:
        return 0
    return parts if stride == 1 else parts - (parts + 3) // 4


def verify_build(build, target, harness):
    require(build["target"] == target, f"unexpected target {build['target']}")
    require(build["cargo"].startswith("cargo 1.100.1 "), "unexpected Cargo version")
    require(build["release_profile"] == PROFILE, "unexpected release profile")
    require(build["rustflags"] == build["encoded_rustflags"] == "", "expected default rustflags")
    require(build["harness_sha256"] == harness, "harness does not match the recorded SHA-256")
    require(build["variants"].keys() == PINS.keys(), "expected both source variants")
    for arm, commit in PINS.items():
        require(build["variants"][arm]["commit"] == commit, f"unexpected source pin for {arm}")
        require(build["variants"][arm]["source_sha256"].keys() == DSP_FILES,
                f"unexpected source receipt at {arm}")


def verify_pinned_blobs(repo, source_hashes):
    env = {**os.environ, "GIT_NO_LAZY_FETCH": "1"}
    for arm, commit in PINS.items():
        for name, digest in source_hashes[arm].items():
            data = subprocess.check_output(["git", "-C", str(repo), "show", f"{commit}:{name}"], env=env)
            require(hashlib.sha256(data).hexdigest() == digest, f"Git blob hash mismatch in {arm}/{name}")


def eq_rounded(reported, exact, digits, field):
    value = Decimal(reported)
    tolerance = Fraction(1, 2 * 10**digits)
    require(
        value.is_finite() and abs(Fraction(value) - exact) <= tolerance,
        f"recorded {field} {reported} differs from recomputation {float(exact):.{digits}f}",
    )


@dataclass(frozen=True)
class Pair:
    round_number: int
    first: str
    main_ns: int
    pr_ns: int

    @property
    def ratio(self):
        return Fraction(self.main_ns, self.pr_ns)


def verified_cases(folder, rounds):
    raw = read_table(folder / "timing.tsv")
    reported = read_table(folder / "timing-summary.tsv")
    require(len(raw) == 2 * rounds * len(CASES), f"unexpected timing row count in {folder.name}")
    require(len(reported) == len(CASES), f"unexpected summary row count in {folder.name}")
    rows = iter(raw)
    for case_no, ((parts, stride), blocks) in enumerate(CASES.items()):
        active = active_partitions(parts, stride)
        pairs = []
        for round_number in range(1, rounds + 1):
            order = ARMS if (round_number + case_no) % 2 else ARMS[::-1]
            elapsed = {}
            for position, arm in enumerate(order, start=1):
                row = next(rows)
                integers = tuple(
                    int(row[field])
                    for field in ("partitions", "stride", "active", "round", "position", "blocks")
                )
                require(
                    integers == (parts, stride, active, round_number, position, blocks)
                    and row["variant"] == arm,
                    f"unexpected pair membership or launch order in {folder.name}, "
                    f"{parts}/{stride} round {round_number}",
                )
                elapsed[arm] = int(row["elapsed_ns"])
                require(elapsed[arm] > 0, f"nonpositive duration in {folder.name}")
            pairs.append(Pair(round_number, order[0], elapsed["main"], elapsed["pr4649"]))

        ratios = [pair.ratio for pair in pairs]
        center = median(ratios)
        row = reported[case_no]
        fields = ("partitions", "stride", "active", "rounds")
        require(tuple(int(row[k]) for k in fields) == (parts, stride, active, rounds),
                f"summary shape differs in {folder.name}")
        for arm, field in (("main", "main_ns"), ("pr", "pr_ns")):
            us = Fraction(median([Fraction(getattr(pair, field)) for pair in pairs]), blocks * 1000)
            eq_rounded(row[f"{arm}_median_us"], us, 5, f"{arm} median us")
        eq_rounded(row["paired_median_speedup"], center, 5, "paired median ratio")
        eq_rounded(row["min_pair_speedup"], min(ratios), 5, "minimum ratio")
        eq_rounded(row["max_pair_speedup"], max(ratios), 5, "maximum ratio")
        eq_rounded(row["paired_time_reduction_pct"], 100 * (1 - 1 / center), 2, "time reduction")
        yield parts, stride, active, blocks, pairs


def flagged_indexes(values):
    log_values = [math.log(value) for value in values]
    q1, _, q3 = quantiles(log_values, n=4, method="inclusive")
    whisker = 1.5 * (q3 - q1)
    return {i for i, value in enumerate(log_values) if value < q1 - whisker or value > q3 + whisker}


def five(value):
    return f"{float(value):.5f}"


def timing_rows(label, parts, stride, active, blocks, pairs):
    ratios = [pair.ratio for pair in pairs]
    main_ns = [pair.main_ns for pair in pairs]
    pr_ns = [pair.pr_ns for pair in pairs]
    ratio_flags = flagged_indexes(ratios)
    main_flags = flagged_indexes(main_ns)
    pr_flags = flagged_indexes(pr_ns)
    leave_one_out = [median(ratios[:i] + ratios[i + 1:]) for i in range(len(ratios))]
    sensitivity = median([ratio for i, ratio in enumerate(ratios) if i not in ratio_flags])
    by_first = [median([pair.ratio for pair in pairs if pair.first == arm]) for arm in ARMS]
    faster = sum(ratio > 1 for ratio in ratios)
    slower = sum(ratio < 1 for ratio in ratios)
    center = median(ratios)
    timing_row = (
        label, parts, stride, active, blocks, len(pairs),
        five(median(main_ns) / blocks / 1000), five(median(pr_ns) / blocks / 1000),
        five(center), five(min(ratios)), five(max(ratios)), five(100 * (1 - 1 / center)),
        faster, slower, len(pairs) - faster - slower,
        five(by_first[0]), five(by_first[1]),
        len(ratio_flags), len(main_flags), len(pr_flags), five(sensitivity),
        five(min(leave_one_out)), five(max(leave_one_out)),
    )
    paired_rows = [
        (label, parts, stride, active, blocks, pair.round_number, pair.first, pair.main_ns, pair.pr_ns,
         five(pair.main_ns / blocks / 1000), five(pair.pr_ns / blocks / 1000), five(pair.ratio),
         int(i in ratio_flags), int(i in main_flags), int(i in pr_flags))
        for i, pair in enumerate(pairs)
    ]
    return timing_row, paired_rows


def numeric_results(folder):
    expected = {
        ("stream", parts, stride): (12 + parts + 2) * 1024
        for parts, stride in STREAM_CASES
    }
    expected.update({("periodic", parts, stride): 16 * 1024 for parts, stride in CASES})
    rows = read_table(folder / "numerics.tsv")
    unit_receipt = (folder / "unit-tests.txt").read_text(encoding="utf-8").splitlines()
    require(len(rows) == 2 * len(expected) and len(unit_receipt) == 2,
            f"unexpected numerical or unit test count in {folder.name}")
    for line, arm in zip(unit_receipt, ARMS):
        require(
            re.fullmatch(
                rf"{arm}: test result: ok\. 14 passed; 0 failed; 1 ignored; "
                r"0 measured; 0 filtered out; finished in [0-9.]+s", line,
            ),
            f"unexpected unit test result in {folder.name}",
        )
        observed = set()
        peaks, rms_values = [], []
        for row in rows:
            if row["variant"] != arm:
                continue
            parts, stride = int(row["partitions"]), int(row["stride"])
            key = row["mode"], parts, stride
            active = active_partitions(parts, stride)
            require(key in expected and key not in observed, f"unexpected numerical case {key}")
            require(int(row["active"]) == active and int(row["samples"]) == expected[key],
                    f"incorrect sample coverage {key}")
            peak, rms = Decimal(row["relative_peak"]), Decimal(row["relative_rms"])
            require(
                peak.is_finite() and rms.is_finite()
                and 0 <= peak < PEAK_LIMIT and 0 <= rms < RMS_LIMIT,
                f"numerical threshold exceeded at {key}",
            )
            require(active > 0 or peak == rms == 0, "nonzero error for silent IR")
            observed.add(key)
            peaks.append(peak)
            rms_values.append(rms)
        require(observed == expected.keys(), f"missing numerical case for {arm}")
        yield arm, len(observed), sum(expected.values()), max(peaks), max(rms_values), 14, 0, 1


def audit(evidence, harness_dir, out, repo):
    harness = {name: hashlib.sha256((harness_dir / name).read_bytes()).hexdigest()
               for name in HARNESS_FILES}
    topology = {int(row["logical_cpu"]): row for row in read_table(evidence / "topology.tsv")}
    require(topology.keys() == {11, 18, 29}, "unexpected topology receipt")
    require(len({(row["socket"], row["physical_core"]) for row in topology.values()}) == 3,
            "expected distinct physical cores for these three CPU assignments")
    require(len({row["socket"] for row in topology.values()}) == 1, "expected one CPU socket")
    require(topology[11]["l3_id"] == topology[29]["l3_id"] != topology[18]["l3_id"],
            "expected the two formal cores to share the L3 cache")

    run_rows, results, all_pairs, numeric = [], [], [], []
    builds = {}
    source_hashes = None
    host_fingerprint = None
    for label, (dirname, target, cpu, rounds) in RUNS.items():
        folder = evidence / dirname
        recorded = receipt(folder / "run-bench.json")
        build = recorded["build"]
        verify_build(build, target, harness)
        hashes = {arm: build["variants"][arm]["source_sha256"] for arm in ARMS}
        if source_hashes is None:
            source_hashes = hashes
        require(hashes == source_hashes, f"archived source hashes differ in {label}")
        if target not in builds:
            builds[target] = build
        if label != "pilot-18":
            require(build == builds[target], f"formal build receipts differ for {target}")

        host = recorded["host"]
        fingerprint = tuple(host[key] for key in ("os", "kernel", "arch", "cpu"))
        if host_fingerprint is None:
            host_fingerprint = fingerprint
        require(fingerprint == host_fingerprint and host["os"] == "Linux", "host record differs")
        require(host["affinity"] == [cpu], f"wrong affinity receipt in {label}")
        require(host["thread_siblings"] == topology[cpu]["smt_siblings"], f"SMT receipt differs in {label}")
        sibling, = (value for value in host["thread_siblings"].split(",") if value != str(cpu))
        busy = recorded["bench_cpu_busy_percent"][f"cpu{sibling}"]

        elapsed = 0
        for parts, stride, active, blocks, pairs in verified_cases(folder, rounds):
            row, pair_rows = timing_rows(label, parts, stride, active, blocks, pairs)
            results.append(row)
            all_pairs.extend(pair_rows)
            elapsed += sum(pair.main_ns + pair.pr_ns for pair in pairs)
        run_rows.append((
            label, target, cpu, topology[cpu]["physical_core"], topology[cpu]["socket"], sibling,
            busy, rounds, len(CASES) * rounds, 2 * len(CASES) * rounds, f"{elapsed / 1e9:.6f}",
            topology[cpu]["l3_id"],
        ))

    checks = (
        ("native-linux", "correctness/linux-check", "host", [11], builds["host"]),
        ("windows-gnu-wine", "correctness/wine-check", "x86_64-pc-windows-gnu", [11],
         builds["x86_64-pc-windows-gnu"]),
        ("pilot-18", "pilot", "host", [18, 19], receipt(evidence / "pilot/run-bench.json")["build"]),
    )
    reference = None
    for label, dirname, target, affinity, benchmark_build in checks:
        folder = evidence / dirname
        recorded = receipt(folder / "run-check.json")
        verify_build(recorded["build"], target, harness)
        require(recorded["build"] == benchmark_build, f"check used a different build in {label}")
        require(recorded["host"]["affinity"] == affinity, f"check affinity differs in {label}")
        numeric.extend((label, *row) for row in numeric_results(folder))
        waveform_metrics = (folder / "numerics.tsv").read_bytes()
        if reference is None:
            reference = waveform_metrics
        require(waveform_metrics == reference, f"numerical metrics differ in {label}")

    if repo is not None:
        verify_pinned_blobs(repo, source_hashes)
        print("Verified eight pinned Git blob hashes without building either variant.")
    out.mkdir(parents=True, exist_ok=True)
    write_table(out / "runs.tsv", (
        "run", "target", "logical_cpu", "physical_core", "socket", "smt_sibling", "sibling_busy_pct",
        "pairs_per_case", "pairs", "timed_regions", "timed_seconds", "l3_id",
    ), run_rows)
    write_table(out / "timing.tsv", (
        "run", "partitions", "stride", "active", "blocks", "pairs",
        "main_median_us", "pr_median_us", "paired_median_speedup", "min_pair_speedup",
        "max_pair_speedup", "paired_time_reduction_pct", "pr_faster_pairs", "pr_slower_pairs",
        "tied_pairs", "median_main_first", "median_pr_first", "ratio_flags", "main_time_flags",
        "pr_time_flags", "median_without_ratio_flags", "leave_one_out_min", "leave_one_out_max",
    ), results)
    pair_header = (
        "run", "partitions", "stride", "active", "blocks", "round", "first", "main_ns", "pr_ns",
        "main_us", "pr_us", "ratio", "ratio_flag", "main_time_flag", "pr_time_flag",
    )
    write_table(out / "pairs.tsv", pair_header, all_pairs)
    write_table(out / "outliers.tsv", pair_header, (row for row in all_pairs if any(row[-3:])))
    write_table(out / "numerics.tsv", (
        "run", "variant", "cases", "samples", "max_relative_peak", "max_relative_rms",
        "unit_passed", "unit_failed", "unit_ignored",
    ), numeric)
    formal = sum(row[8] for row in run_rows if row[0] != "pilot-18")
    pilot = sum(row[8] for row in run_rows if row[0] == "pilot-18")
    print(f"Verified {formal} formal pairs and {pilot} pilot pairs against the recorded summaries.")
    print("Validated all numerical thresholds and matched check and timing build receipts.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, default=ROOT / "evidence")
    parser.add_argument("--harness", type=Path, default=ROOT / "harness")
    parser.add_argument("--out", type=Path, required=True, help="directory for derived TSV tables")
    parser.add_argument("--repo", type=Path, help="local Git repository to verify the source hashes")
    args = parser.parse_args()
    try:
        audit(args.evidence, args.harness, args.out, args.repo)
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"audit failed: {error}\n")


if __name__ == "__main__":
    main()
