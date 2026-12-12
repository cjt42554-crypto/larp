#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare D3D12 timestamp pairs from two selected-dispatch captures."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import re
from statistics import median, quantiles


MARKER = "selected dispatch timing: v1 "
COLOR = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
PROGRAM = re.compile(r"[0-9a-f]{16}")
COUNTERS = (
    "observed", "allocation_lost", "capacity_lost", "pending", "abandoned",
    "clock_lost", "invalid", "export_lost", "exported", "repeats",
)
LOSSES = (
    "allocation_lost", "capacity_lost", "abandoned",
    "clock_lost", "invalid", "export_lost", "repeats",
)


@dataclass(frozen=True)
class Row:
    queue: str
    groups: tuple[int, int, int]
    hertz: int
    begin: int
    end: int

    def elapsed_us(self):
        return (self.end - self.begin) * 1_000_000 / self.hertz


@dataclass
class Window:
    index: int
    totals: dict[str, int]
    rows: list[Row]


REPORT_ROWS = 16_384


def uint(value, bits):
    if re.fullmatch(r"[0-9]+", value) is None or not 0 <= int(value) < 2**bits:
        raise ValueError(f"expected an unsigned {bits}-bit integer")
    return int(value)


def parse_rows(raw):
    if raw == "-":
        return []
    rows = []
    for chunk in raw.split(";"):
        fields = chunk.split(",")
        if len(fields) != 7 or fields[0] not in ("graphics", "compute"):
            raise ValueError("invalid queue or field count in timestamp row")
        queue, a, b, c, hertz, begin, end = fields
        hz, t0, t1 = (uint(item, 64) for item in (hertz, begin, end))
        if hz == 0 or t1 < t0:
            raise ValueError("invalid frequency or reversed timestamp")
        rows.append(Row(queue, (uint(a, 32), uint(b, 32), uint(c, 32)), hz, t0, t1))
    return rows


def read_capture(stream):
    windows = []
    names = {"program", "window", "rows", *COUNTERS}
    program = None
    previous = dict.fromkeys(COUNTERS, 0)
    clocks = {}
    for lineno, line in enumerate(stream, start=1):
        line = COLOR.sub("", line)
        if MARKER not in line:
            continue
        try:
            items = [text.split("=", 1) for text in line.split(MARKER, 1)[1].strip().split()]
            fields = dict(items)
            if len(items) != len(fields) or fields.keys() != names:
                raise ValueError("missing, duplicated or unexpected v1 fields")
            name = fields["program"]
            if PROGRAM.fullmatch(name) is None or (program is not None and name != program):
                raise ValueError("selected program changed")
            index = uint(fields["window"], 64)
            if index != len(windows) + 1:
                raise ValueError("missing or reordered report windows")
            totals = {key: uint(fields[key], 64) for key in COUNTERS}
            if any(totals[key] < previous[key] for key in COUNTERS if key != "pending"):
                raise ValueError("cumulative count went backwards")
            if totals["observed"] != sum(totals[key] for key in COUNTERS if key not in {"observed", "repeats"}):
                raise ValueError("coverage counters do not account for recorded dispatches")
            rows = parse_rows(fields["rows"])
            if len(rows) != totals["exported"] - previous["exported"]:
                raise ValueError("timestamp rows do not match the exported count")
            if len(rows) > REPORT_ROWS:
                raise ValueError("timestamp rows exceed the runtime window limit")
            for row in rows:
                if clocks.setdefault(row.queue, row.hertz) != row.hertz:
                    raise ValueError("queue frequency changed within the capture")
        except ValueError as error:
            raise ValueError(f"capture line {lineno}: {error}") from error
        program = name
        windows.append(Window(index, totals, rows))
        previous = totals
    if program is None:
        raise ValueError("no selected dispatch timing v1 records")
    return program, windows


def metric(values):
    if not values:
        return {"samples": 0, "p50_us": None, "p95_us": None}
    p95 = quantiles(values, n=100, method="inclusive")[94] if len(values) > 1 else values[0]
    return {"samples": len(values), "p50_us": median(values), "p95_us": p95}


def select(windows, bounds):
    first, last = bounds if bounds is not None else (1, len(windows))
    if not 1 <= first <= last <= len(windows):
        raise ValueError("window bounds must select existing complete report windows")
    inherited = windows[first - 2].totals if first > 1 else dict.fromkeys(COUNTERS, 0)
    final = windows[last - 1].totals
    losses = {key: final[key] - inherited[key] for key in LOSSES}
    values = defaultdict(list)
    clocks = {}
    for window in windows[first - 1:last]:
        for sample in window.rows:
            values[(sample.queue, *sample.groups)].append(sample.elapsed_us())
            clocks[sample.queue] = sample.hertz
    available = final["exported"] - inherited["exported"]
    return {
        "windows": [first, last],
        "recorded_delta": final["observed"] - inherited["observed"],
        "exported": available,
        "pending_at_start": inherited["pending"],
        "pending_at_end": final["pending"],
        "losses": losses,
        "queue_hz": clocks,
        "complete_accounting": bool(available) and not any(losses.values())
        and not inherited["pending"] and not final["pending"],
    }, values


def compare(a, b, a_bounds=None, b_bounds=None):
    if a[0] != b[0]:
        raise ValueError("capture arms select different guest programs")
    a_cov, first = select(a[1], a_bounds)
    b_cov, second = select(b[1], b_bounds)
    covered = a_cov["complete_accounting"] and b_cov["complete_accounting"]
    shapes = []
    for key in sorted(first.keys() | second.keys()):
        queue, *groups = key
        a_metric, b_metric = metric(first.get(key, [])), metric(second.get(key, []))
        reason = None
        if not covered:
            reason = "incomplete_accounting"
        elif key not in first or key not in second:
            reason = "unmatched_dispatch_shape"
        elif a_cov["queue_hz"][queue] != b_cov["queue_hz"][queue]:
            reason = "different_queue_clocks"
        deltas = {}
        for k in ("p50_us", "p95_us"):
            before, after = a_metric[k], b_metric[k]
            deltas[k] = {
                "absolute_us": after - before if reason is None else None,
                "percent": (after / before - 1) * 100 if reason is None and before else None,
            }
        shapes.append({
            "queue": queue, "groups": groups, "a": a_metric, "b": b_metric,
            "delta": deltas, "delta_withheld": reason,
        })
    return {
        "program": a[0],
        "metric": "gpu_elapsed_time_per_direct_host_dispatch",
        "window_basis": "fence_landing_report",
        "same_shapes": first.keys() == second.keys(),
        "comparable_shapes": sum(s["delta_withheld"] is None for s in shapes),
        "a": a_cov,
        "b": b_cov,
        "shapes": shapes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)
    parser.add_argument("--a-windows", type=int, nargs=2, metavar=("FIRST", "LAST"))
    parser.add_argument("--b-windows", type=int, nargs=2, metavar=("FIRST", "LAST"))
    args = parser.parse_args()
    try:
        with args.a.open(encoding="utf-8-sig") as a, args.b.open(encoding="utf-8-sig") as b:
            result = compare(read_capture(a), read_capture(b), args.a_windows, args.b_windows)
    except (OSError, ValueError) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
