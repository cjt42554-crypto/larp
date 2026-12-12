#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify complete readbacks against the rebuilt oracle and summarize paired timings."""

from argparse import ArgumentParser
from collections import defaultdict
import csv
import hashlib
from itertools import product
from pathlib import Path
from statistics import median, quantiles
import struct

from fixture import CASES, build_case
from rounding import identify

ROOT = Path(__file__).resolve().parent
ARMS = ("mainline", "pr")
TIMED = tuple(case for case in CASES if case.kind == "timed")
STAGES = {
    "values": tuple(case for case in CASES if case.kind in ("timed", "values")),
    "diagnostic": tuple(case for case in CASES if case.kind == "diagnostic"),
    "forward": TIMED,
    "reverse": TIMED,
}
PAIR_IDS = set(product(range(2), range(64)))


def read_table(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def write_table(path, columns, rows):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def verify_shader_receipt(folder):
    receipt = folder / "shader-inputs.sha256"
    if not receipt.exists():
        return False
    heap = int((folder / "heap-size").read_text().strip())
    entries = [line.split(maxsplit=1) for line in receipt.read_text().splitlines()]
    expected = {row["arm"]: row["dxil_sha256"] for row in read_table(ROOT / "shaders/manifest.tsv")
                if int(row["heap_size"]) == heap}
    assert len(entries) == 3 and set(expected) == set(ARMS)
    for (digest, name), arm in zip(entries, ARMS):
        assert name == f"shaders/{heap}/{arm}.dxil"
        assert digest == expected[arm]
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest
    return True


def check_values(folder, stage, rounding, expected):
    results = {}
    for row in read_table(folder / "readbacks.tsv"):
        key = (row["fixture"], row["role"], int(row["iteration"]), row["buffer"])
        assert key not in results, key
        results[key] = row
    receipt = verify_shader_receipt(folder)
    summary, timed_with_correct_values = [], set()
    required_failure = False
    copies = 12 if stage == "diagnostic" else 3 if stage == "values" else 1
    for case in STAGES[stage]:
        work, output, info = expected[case.name]
        strides = struct.Struct(f"<{len(work) + len(output)}I")
        both_correct = True
        for arm in ARMS:
            data = (folder / f"{case.name}-{arm}.bin").read_bytes()
            assert len(data) == copies * strides.size, (folder, case.name, arm)
            totals = []
            for i, packed in enumerate(strides.iter_unpack(data)):
                differences = 0
                for name, model, actual in (("workspace", work, packed[:len(work)]),
                                            ("output", output, packed[len(work):])):
                    key = (case.name, arm, i, name)
                    row = results.pop(key)
                    wrong = [j for j, (a, b) in enumerate(zip(model, actual)) if a != b]
                    assert int(row["words"]) == len(model) and int(row["mismatches"]) == len(wrong), key
                    fields = tuple(row[column] for column in ("first_index", "expected", "actual"))
                    if wrong:
                        index = wrong[0]
                        assert tuple(map(int, fields)) == (index, model[index], actual[index]), key
                    else:
                        assert fields == ("-", "-", "-"), key
                    differences += len(wrong)
                totals.append(differences)
            correct = not any(totals)
            if not correct and (stage != "diagnostic" or arm == "pr"):
                required_failure = True
            both_correct &= correct
            model = "operation_slots" if case.kind == "diagnostic" else "rounds"
            summary.append((stage, case.name, arm, model, rounding, receipt, info["groups"],
                            info["same_slot"], info["earlier_slot"], info["later_slot"], info["cross_round"],
                            len(work) + len(output), copies, sum(count != 0 for count in totals),
                            min(totals), max(totals), sum(totals)))
        if case.kind == "timed" and both_correct:
            timed_with_correct_values.add(case.name)
    assert not results, results.keys()
    return summary, timed_with_correct_values, required_failure


def check_timing(folder, stage, eligible):
    samples = defaultdict(dict)
    for row in read_table(folder / "timing.tsv"):
        case, order = row["fixture"], row["order"]
        phase, pair = int(row["pass"]), int(row["pair"])
        assert order == ("AB" if (phase + pair) % 2 == 0 else "BA")
        assert (phase, pair) not in samples[case], (stage, case, phase, pair)
        frequency, mainline, pr = (int(row[column]) for column in ("hz", "mainline_ticks", "pr_ticks"))
        assert frequency > 0
        a, b, c, d = (int(row[column]) for column in ("first_start", "first_stop", "second_start", "second_stop"))
        valid = a < b <= c < d
        raw_durations = (max(0, b - a), max(0, d - c))
        assert (row["valid"] == "1") == valid
        assert (mainline, pr) == (raw_durations if order == "AB" else raw_durations[::-1])
        samples[case][phase, pair] = (frequency, mainline, pr, valid, order)
    assert samples.keys() == eligible, (stage, list(samples), eligible)
    for case in TIMED:
        if case.name not in eligible:
            yield (stage, case.name, 0, 0, 0, *("-" for _ in range(9)))
            continue
        raw = samples[case.name]
        assert raw.keys() == PAIR_IDS, (stage, case.name)
        accepted = [(a * 1e6 / hz, b * 1e6 / hz, order) for hz, a, b, valid, order in raw.values() if valid]
        assert {order for _, _, order in accepted} == {"AB", "BA"}, (stage, case.name)
        mainline, pr, _ = zip(*accepted)
        pairs = [100 * (b / a - 1) for a, b, _ in accepted]
        low, _, high = quantiles(pairs, n=4, method="inclusive")
        by_order = tuple(median(100 * (b / a - 1) for a, b, order in accepted if order == label)
                         for label in ("AB", "BA"))
        stats = (median(mainline), median(pr), quantiles(mainline, n=20, method="inclusive")[-1],
                 quantiles(pr, n=20, method="inclusive")[-1], median(pairs), low, high, *by_order)
        yield (stage, case.name, len(raw), len(accepted), len(raw) - len(accepted),
               *(f"{value:.3f}" for value in stats))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="directory containing the probe and stage directories")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--probe", type=Path, help="alternate conversion.tsv")
    parser.add_argument("--stages", nargs="+", choices=tuple(STAGES), default=tuple(STAGES))
    args = parser.parse_args()
    rounding = identify(args.probe or args.capture / "probe/conversion.tsv")
    expected = {}
    for stage in args.stages:
        for case in STAGES[stage]:
            if case.name not in expected:
                _, blobs, metadata = build_case(case, rounding)
                expected[case.name] = (blobs[-2], blobs[-1], metadata)
    summary, timing, failure = [], [], False
    for stage in args.stages:
        path = args.capture / stage
        rows, eligible, wrong = check_values(path, stage, rounding, expected)
        summary.extend(rows)
        failure |= wrong
        if stage in ("forward", "reverse"):
            timing.extend(check_timing(path, stage, eligible))
    args.destination.mkdir(parents=True, exist_ok=True)
    write_table(args.destination / "readback-summary.tsv",
                ("stage", "fixture", "arm", "oracle", "conversion_mode", "dxil_receipt_checked", "groups",
                 "same_slot_cross_lane", "earlier_slot_cross_lane", "later_slot_cross_lane", "cross_round",
                 "words_per_dispatch", "dispatches", "failing_dispatches", "min_wrong_words",
                 "max_wrong_words", "total_wrong_words"), summary)
    write_table(args.destination / "timing-summary.tsv",
                ("stage", "fixture", "recorded_pairs", "valid_pairs", "rejected_pairs", "mainline_p50_us",
                 "pr_p50_us", "mainline_p95_us", "pr_p95_us", "paired_median_pct", "paired_q1_pct",
                 "paired_q3_pct", "AB_median_pct", "BA_median_pct"), timing)
    print(f"Checked {len(summary)} readback rows using {rounding}, with {len(timing)} timing summaries.")
    return 2 if failure else 0


if __name__ == "__main__":
    raise SystemExit(main())
