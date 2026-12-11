#!/usr/bin/env python3
"""Compare recorded GPU stretches for the four selected compute programs."""

import argparse
import csv
from fractions import Fraction
import json
from pathlib import Path
import re

from queue_timing import JOIN, log_encoding, unwrap, utc_bound


MESSAGE = "selected compute zones (LARP_CARD_TIMES) "
QUEUES = ("graphics", "compute")
PROGRAMS = ("f8425d3c03df62a0", "e4576c6eca0f8ce3", "0709e8356abd9082", "b22a16a178976e1b")


def window_id(text):
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)", text):
        raise ValueError(f"expected a zoned report timestamp, got {text!r}")
    stamp = utc_bound(text)
    second, _, fraction = stamp.partition(".")
    return f"{second}.{fraction.ljust(6, '0')}Z"


def integer(value, minimum=0):
    return type(value) is int and value >= minimum


def check_window(window):
    if not integer(window["schema"], 1) or window["schema"] != 1:
        raise ValueError("unsupported compute-zone report schema")
    if not integer(window["frames"]) or not integer(window["marks_not_taken"]):
        raise ValueError("invalid frame or untaken-mark count")
    queues = window["queues"]
    if not isinstance(queues, dict) or set(queues) != set(QUEUES):
        raise ValueError("expected graphics and compute queues")
    for queue in queues.values():
        hz = queue["clock_hz"]
        if hz is not None and not integer(hz, 1):
            raise ValueError("a recorded clock must be positive")
        if not isinstance(queue["zones"], dict) or set(queue["zones"]) != set(PROGRAMS):
            raise ValueError("unexpected tracked compute programs")
        for zone in queue["zones"].values():
            if zone is None:
                continue
            if not integer(zone["stretches"], 1) or not all(integer(zone[k]) for k in ("ticks", "longest_ticks")):
                raise ValueError("invalid stretch or tick count")
            if not zone["longest_ticks"] <= zone["ticks"] <= zone["longest_ticks"] * zone["stretches"]:
                raise ValueError("total ticks disagree with the longest stretch")


def read_windows(path):
    reports = {}
    with path.open(encoding=log_encoding(path)) as log:
        for physical in unwrap(log):
            line = physical.replace(JOIN, "")
            if MESSAGE not in line:
                continue
            stamp = window_id(line.split(maxsplit=1)[0])
            try:
                report = json.loads(line.split(MESSAGE, 1)[1])
                check_window(report)
            except (TypeError, KeyError, ValueError) as exc:
                raise ValueError(f"invalid compute-zone report at {stamp}: {exc}") from exc
            if stamp in reports:
                raise ValueError(f"duplicate compute-zone report at {stamp}")
            reports[stamp] = {**report, "utc": stamp}
    if not reports:
        raise ValueError(f"no selected compute-zone reports in {path}")
    return reports


def read_pairs(path, baseline, candidate):
    pairs, labels, used_a, used_b = [], set(), set(), set()
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source, delimiter="\t")
        if reader.fieldnames != ["pair", "baseline_utc", "candidate_utc"]:
            raise ValueError("pair manifest needs pair, baseline_utc and candidate_utc TSV columns")
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"malformed pair row at line {reader.line_num}")
            label = row["pair"].strip()
            a, b = (window_id(row[field].strip()) for field in ("baseline_utc", "candidate_utc"))
            if not label or label in labels or a in used_a or b in used_b:
                raise ValueError("each pair label and each report timestamp must be used once")
            if a not in baseline or b not in candidate:
                raise ValueError(f"pair {label!r} refers to a report absent from its capture")
            labels.add(label)
            used_a.add(a)
            used_b.add(b)
            pairs.append((label, a, b))
    if not pairs:
        raise ValueError("pair manifest is empty")
    return pairs


def observation(window, queue, program):
    values = window["queues"][queue]
    return (window["frames"], values["clock_hz"], values["zones"][program])


def timing(row, metric):
    frames, hz, zone = row
    if hz is None or zone is None:
        return None
    weight = frames if metric == "ms_per_frame" else zone["stretches"]
    if weight == 0:
        return None
    return Fraction(zone["ticks"] * 1000, hz), weight


def weighted(rows, metric):
    usable = [m for row in rows if (m := timing(row, metric)) is not None]
    if not usable:
        return None
    return sum(ms for ms, _ in usable) / sum(weight for _, weight in usable)


def numeric(value):
    return None if value is None else float(value)


def summarize(rows):
    observed = [row for row in rows if row[2] is not None]
    clocked = [(frames, hz, zone) for frames, hz, zone in observed if hz is not None]
    longest = [Fraction(zone["longest_ticks"] * 1000, hz) for _, hz, zone in clocked]
    return {
        "windows": len(rows),
        "frames": sum(row[0] for row in rows),
        "observed_windows": len(observed),
        "observed_frames": sum(row[0] for row in observed),
        "observed_stretches": sum(row[2]["stretches"] for row in observed) if observed else None,
        "clocked_windows": len(clocked),
        "clocked_frames": sum(row[0] for row in clocked),
        "clocked_stretches": sum(row[2]["stretches"] for row in clocked) if clocked else None,
        "ms_per_frame": numeric(weighted(rows, "ms_per_frame")),
        "ms_per_stretch": numeric(weighted(rows, "ms_per_stretch")),
        "longest_stretch_ms": numeric(max(longest, default=None)),
    }


def compare_rows(pairs, metric):
    common = [(a, b) for a, b in pairs if timing(a, metric) is not None and timing(b, metric) is not None]
    a = weighted([record[0] for record in common], metric)
    b = weighted([record[1] for record in common], metric)
    return {
        "covered_pairs": len(common),
        "baseline": numeric(a),
        "candidate": numeric(b),
        "delta": None if a is None else float(b - a),
        "percent": None if not a else float(100 * (b / a - 1)),
    }


def capture_counts(windows):
    return {
        "windows": len(windows),
        "frames": sum(w["frames"] for w in windows.values()),
        "marks_not_taken": sum(w["marks_not_taken"] for w in windows.values()),
        "windows_with_untaken_marks": sum(w["marks_not_taken"] > 0 for w in windows.values()),
    }


def compare(baseline, candidate, pairs):
    metrics = ("ms_per_frame", "ms_per_stretch")
    zones = []
    for queue in QUEUES:
        for program in PROGRAMS:
            def records(windows):
                return {key: observation(window, queue, program) for key, window in windows.items()}

            before, after = records(baseline), records(candidate)
            pairs_data = [(before[a], after[b]) for _, a, b in pairs]
            zones.append({
                "queue": queue,
                "program": program,
                "baseline": summarize(before.values()),
                "candidate": summarize(after.values()),
                "observed_pairs": sum(a[2] is not None and b[2] is not None for a, b in pairs_data),
                "paired": {m: compare_rows(pairs_data, m) for m in metrics},
                "by_pair": [{"pair": pair[0], **{m: compare_rows([rows], m) for m in metrics}}
                            for pair, rows in zip(pairs, pairs_data)],
            })
    return {
        "baseline_counts": capture_counts(baseline),
        "candidate_counts": capture_counts(candidate),
        "baseline_windows": list(baseline.values()),
        "candidate_windows": list(candidate.values()),
        "pairs": [{"pair": label, "baseline_utc": a, "candidate_utc": b,
                   "baseline_marks_not_taken": baseline[a]["marks_not_taken"],
                   "candidate_marks_not_taken": candidate[b]["marks_not_taken"]} for label, a, b in pairs],
        "zones": zones,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cmds = cli.add_subparsers(dest="command", required=True)
    listing = cmds.add_parser("windows", help="show the available report timestamps and raw counts")
    listing.add_argument("log", type=Path)
    paired = cmds.add_parser("compare", help="compare two explicitly paired captures")
    paired.add_argument("baseline", type=Path)
    paired.add_argument("candidate", type=Path)
    paired.add_argument("pairs", type=Path)
    args = cli.parse_args()
    try:
        if args.command == "windows":
            output = list(read_windows(args.log).values())
        else:
            a, b = read_windows(args.baseline), read_windows(args.candidate)
            output = compare(a, b, read_pairs(args.pairs, a, b))
    except (OSError, ValueError) as exc:
        cli.error(str(exc))
    print(json.dumps(output, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
