#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Recompute binary16 outputs and audit paired GPU timestamp records."""

from argparse import ArgumentParser
from collections import defaultdict
import csv
from itertools import product
from pathlib import Path
from statistics import median, quantiles
import struct

from fixture import build_case
from rounding import identify


ADAPTERS = ("radeon", "nvidia")
VALUES = ("rounding-g1", "snapshot-g1", "snapshot-g4", "short-g1", "short-g8", "long-g1", "long-g8")
TIMED = ("short-g1", "short-g8", "long-g1", "long-g8")
PAIRS = frozenset(product(range(2), range(64)))


def read_table(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def expected(case, rounding):
    length, groups = case.split("-g")
    _, blobs, metadata = build_case(int(groups), length, length == "snapshot", rounding)
    return blobs[-2], blobs[-1], metadata


def compare_readbacks(root, adapter, rounding, stage):
    suite = VALUES if stage == "values" else TIMED
    records = {}
    for row in read_table(root / "readbacks.tsv"):
        key = (row["fixture"], row["role"], int(row["iteration"]), row["buffer"])
        assert key not in records, key
        records[key] = row
    consumed = set()
    for case in suite:
        work, output, metadata = expected(case, rounding)
        snapshots = case.startswith("snapshot")
        replicates = 12 if snapshots else 1
        for role in ("prior", "head"):
            raw = (root / f"{case}-{role}.bin").read_bytes()
            chunk = struct.Struct(f"<{len(work) + len(output)}I")
            assert len(raw) == replicates * chunk.size, (root, case, role)
            totals = []
            for i, actual in enumerate(chunk.iter_unpack(raw)):
                total = 0
                for buf, model, captured in (("workspace", work, actual[:len(work)]),
                                              ("output", output, actual[len(work):])):
                    key = (case, role, i, buf)
                    row = records[key]
                    consumed.add(key)
                    mismatch = [j for j, (a, b) in enumerate(zip(model, captured)) if a != b]
                    assert int(row["words"]) == len(captured)
                    assert int(row["mismatches"]) == len(mismatch), key
                    if mismatch:
                        index = mismatch[0]
                        assert (int(row["first_index"]), int(row["expected"]), int(row["actual"])) == (
                            index, model[index], captured[index]
                        ), key
                    total += len(mismatch)
                totals.append(total)
            if role == "head" or not snapshots:
                assert max(totals) == 0, (adapter, stage, case, role, totals)
            yield (adapter, stage, case, role, rounding, metadata["groups"], metadata["serialized_slots"],
                   metadata["simultaneous_read_write"], len(work) + len(output), replicates,
                   sum(count > 0 for count in totals), min(totals), max(totals), sum(totals))
    assert consumed == records.keys(), (adapter, stage, records.keys() - consumed)


def latency(path, adapter, stage):
    cases = defaultdict(dict)
    for row in read_table(path):
        case = row["fixture"]
        pass_, pair = int(row["pass"]), int(row["pair"])
        order = "AB" if (pass_ + pair) % 2 == 0 else "BA"
        assert row["order"] == order
        assert (pass_, pair) not in cases[case], (case, pass_, pair)
        frequency, a, b = (int(row[column]) for column in ("hz", "prior_ticks", "head_ticks"))
        assert frequency > 0
        recorded_raw = "valid" in row
        valid = row["valid"] == "1" if recorded_raw else True
        if recorded_raw:
            t0, t1, t2, t3 = (int(row[column]) for column in ("first_start", "first_stop", "second_start", "second_stop"))
            assert valid == (t0 < t1 <= t2 < t3)
            durations = (max(0, t1 - t0), max(0, t3 - t2))
            assert (a, b) == (durations if order == "AB" else durations[::-1])
        if valid:
            assert a > 0 and b > 0
        cases[case][pass_, pair] = (frequency, a, b, valid, order)
    assert cases.keys() <= set(TIMED)
    for shape in TIMED:
        recorded = cases[shape]
        complete = recorded.keys() == PAIRS
        if not complete:
            assert adapter == "nvidia" and stage == "time-reverse" and shape == "short-g1", (adapter, stage, shape)
            assert recorded.keys() <= PAIRS
        accepted = [row for row in recorded.values() if row[3]]
        lead = (adapter, stage, shape, len(recorded), len(accepted),
                len(recorded) - len(accepted), len(PAIRS) - len(recorded))
        if len(accepted) < 2 or not complete:
            yield (*lead, *["-"] * 9)
            continue
        a, b = zip(*((aa * 1e6 / f, bb * 1e6 / f) for f, aa, bb, _, _ in accepted))
        changes = [100 * (bb / aa - 1) for aa, bb in zip(a, b)]
        by_order = []
        for ordering in ("AB", "BA"):
            deltas = [100 * (bb / aa - 1) for _, aa, bb, _, order in accepted if order == ordering]
            by_order.append(f"{median(deltas):.3f}" if deltas else "-")
        p95_a = quantiles(a, n=20, method="inclusive")[-1]
        p95_b = quantiles(b, n=20, method="inclusive")[-1]
        q1, _, q3 = quantiles(changes, n=4, method="inclusive")
        measurements = (median(a), median(b), p95_a, p95_b, median(changes), q1, q3)
        yield (*lead, *(f"{value:.3f}" for value in measurements), *by_order)


def write_table(path, columns, rows):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    args.destination.mkdir(parents=True, exist_ok=True)
    compared, measured, modes = [], [], []
    for adapter in ADAPTERS:
        root = args.capture / adapter
        rounding = identify(root / "probe/conversion.tsv")
        modes.append((adapter, rounding))
        compared.extend(compare_readbacks(root / "values", adapter, rounding, "values"))
        for stage in ("time", "time-reverse", "time-reverse-audit"):
            path = root / stage
            if not path.exists():
                assert stage != "time", (adapter, stage)
                continue
            compared.extend(compare_readbacks(path, adapter, rounding, stage))
            measured.extend(latency(path / "timing.tsv", adapter, stage))

    write_table(args.destination / "readback-summary.tsv",
                ("adapter", "capture", "fixture", "role", "rounding", "groups", "all_group_slots",
                 "same_slot_read_write", "words_per_dispatch", "dispatches", "failing_dispatches",
                 "min_wrong_words", "max_wrong_words", "total_wrong_words"), compared)
    write_table(args.destination / "timing-summary.tsv",
                ("adapter", "capture", "fixture", "recorded_pairs", "valid_pairs", "rejected_pairs", "missing_pairs",
                 "prior_p50_us", "head_p50_us", "prior_p95_us", "head_p95_us", "paired_median_pct",
                 "paired_q1_pct", "paired_q3_pct", "AB_median_pct", "BA_median_pct"), measured)
    write_table(args.destination / "conversion-modes.tsv", ("adapter", "measured_rounding"), modes)


if __name__ == "__main__":
    main()
