#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Summarize completed host-wave counter windows or interleaved frame captures."""

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
import json
from math import ceil, isfinite
from pathlib import Path
from statistics import fmean, median
import sys


def table(path, fields, delimiter="\t"):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter=delimiter)
        header = reader.fieldnames or []
        if len(set(header)) != len(header) or not set(fields).issubset(header):
            raise ValueError(f"{path}: expected columns {', '.join(fields)}")
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"{path}:{reader.line_num}: incomplete row")
            yield row


@dataclass(frozen=True)
class Wave:
    site: str
    width: int
    active: int
    hits: int


def read_windows(windows_path):
    windows = {}
    max_rows = ((1 << 32) - 8) // 16
    for row in table(windows_path, ("window", "capacity", "rows", "overflow")):
        key = row["window"]
        capacity, expected, overflow = (int(row[name]) for name in ("capacity", "rows", "overflow"))
        if not key or key in windows:
            raise ValueError(f"duplicate or empty wave window {key!r}")
        if not 0 < capacity <= max_rows or not 0 <= expected <= capacity:
            raise ValueError(f"wave window {key}: invalid size")
        if overflow not in (0, 1) or (overflow and expected != capacity):
            raise ValueError(f"wave window {key}: inconsistent saturation flag")
        windows[key] = dict(row, capacity=capacity, rows=expected, overflow=overflow)
    if not windows:
        raise ValueError("need at least one completed wave window")

    return windows


def iter_waves(rows_path, windows):
    counts = Counter()
    fields = ("window", "site", "wave_width", "active_lanes", "boundary_lanes")
    for row in table(rows_path, fields):
        key, site = row["window"], row["site"]
        width, active, hits = (int(row[field]) for field in fields[2:])
        if key not in windows or not site:
            raise ValueError(f"unexpected wave window/site {key!r}/{site!r}")
        if width not in (32, 64) or not 0 <= hits <= active <= width or active == 0:
            raise ValueError(f"wave window {key}: invalid width or lane counts")
        counts[key] += 1
        if counts[key] > windows[key]["rows"]:
            raise ValueError(f"wave window {key}: readback row count exceeds header")
        yield key, Wave(site, width, active, hits)
    for key, window in windows.items():
        if counts[key] != window["rows"]:
            raise ValueError(f"wave window {key}: readback row count differs from header")


def summarize_waves(windows_path, rows_path, *, omit_overflow=False):
    windows = read_windows(windows_path)
    overflow = [key for key, window in windows.items() if window["overflow"]]
    if overflow and not omit_overflow:
        raise ValueError(f"capture saturated in windows {', '.join(overflow)}; repeat with larger disjoint batches")

    series = defaultdict(Counter)
    for key, wave in iter_waves(rows_path, windows):
        if not windows[key]["overflow"]:
            series[wave.site, wave.width][wave.active, wave.hits] += 1
    stats = []
    for (site, width), histogram in sorted(series.items()):
        visits = histogram.total()
        hits = sum(hit_count * occurrences for (_, hit_count), occurrences in histogram.items())
        active = sum(lane_count * occurrences for (lane_count, _), occurrences in histogram.items())
        by_hits = Counter()
        for (_, hit_count), occurrences in histogram.items():
            by_hits[hit_count] += occurrences
        hit_waves = visits - by_hits[0]
        stats.append({
            "site": site,
            "host_wave_width": width,
            "wave_visits": visits,
            "visits_with_hits": hit_waves,
            "fraction_of_visits_with_hits": hit_waves / visits,
            "active_lane_visits": active,
            "boundary_lane_visits": hits,
            "fraction_of_active_lanes_at_boundary": hits / active,
            "partial_wave_visits": sum(n for (lane_count, _), n in histogram.items() if lane_count < width),
            "visits_by_boundary_lane_count": dict(sorted(by_hits.items())),
        })
    return {
        "captured_windows": len(windows),
        "complete_windows": len(windows) - len(overflow),
        "empty_windows": sum(window["rows"] == 0 for window in windows.values()),
        "omitted_overflow_windows": overflow,
        "sites": stats,
    }


def run_stats(path, metric, skip_first):
    rows = list(table(path, (metric,), delimiter=","))
    if len(rows) <= skip_first:
        raise ValueError(f"{path}: no frame intervals after initial trim")
    for identity in ("ProcessID", "SwapChainAddress"):
        seen = {row[identity] for row in rows if identity in row}
        if len(seen) > 1 or "" in seen:
            raise ValueError(f"{path}: select one {identity} before summarizing")
    values = sorted(float(row[metric]) for row in rows[skip_first:])
    if any(not isfinite(value) or value <= 0 for value in values):
        raise ValueError(f"{path}: frame intervals must be finite and positive")
    result = {"frames": len(values), "mean_ms": fmean(values)}
    for percentile in (50, 95, 99):
        result[f"p{percentile}_ms"] = values[ceil(len(values) * percentile / 100) - 1]
    return result


def summarize_frames(path, metric, *, skip_first=1):
    rows = list(table(path, ("pair", "variant", "csv")))
    if not rows or len(rows) % 2:
        raise ValueError("frame manifest needs two consecutive captures in every pair")
    seen_pairs = set()
    seen_files = set()
    pairs = []
    for offset in range(0, len(rows), 2):
        first, second = rows[offset:offset + 2]
        pair = first["pair"]
        order = first["variant"] + second["variant"]
        if not pair or pair in seen_pairs or pair != second["pair"] or order not in ("AB", "BA"):
            raise ValueError("frame manifest needs consecutive, unique pair IDs, with one A and one B per pair")
        seen_pairs.add(pair)
        stats = {}
        for row in (first, second):
            capture = (path.parent / row["csv"]).resolve()
            if not row["csv"] or capture in seen_files:
                raise ValueError(f"pair {pair}: each capture must have its own CSV")
            seen_files.add(capture)
            stats[row["variant"]] = run_stats(capture, metric, skip_first)
        candidate, baseline = stats["B"], stats["A"]
        delta = {key: candidate[key] - baseline[key] for key in baseline if key != "frames"}
        delta_pct = {key: 100 * value / baseline[key] for key, value in delta.items()}
        pairs.append({
            "pair": pair, "order": order, "runs": stats,
            "delta_ms": delta, "delta_pct": delta_pct,
        })
    return {
        "metric": metric,
        "initial_rows_trimmed_per_capture": skip_first,
        "pairs": pairs,
        "pair_order_counts": dict(sorted(Counter(pair["order"] for pair in pairs).items())),
        "median_paired_delta_ms": {key: median(pair["delta_ms"][key] for pair in pairs) for key in pairs[0]["delta_ms"]},
        "median_paired_delta_pct": {key: median(pair["delta_pct"][key] for pair in pairs) for key in pairs[0]["delta_pct"]},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="mode", required=True)
    waves = subs.add_parser("waves", help="summarize completed host-wave records")
    waves.add_argument("windows", type=Path)
    waves.add_argument("records", type=Path)
    waves.add_argument("--omit-overflow", action="store_true", help="exclude and list incomplete windows")
    frames = subs.add_parser("frames", help="summarize A/B PresentMon captures")
    frames.add_argument("manifest", type=Path)
    frames.add_argument("--metric", choices=("MsBetweenPresents", "FrameTime", "MsBetweenAppStart"), required=True)
    frames.add_argument("--skip-first", type=int, choices=(0, 1), default=1)
    args = parser.parse_args()
    try:
        if args.mode == "waves":
            output = summarize_waves(args.windows, args.records, omit_overflow=args.omit_overflow)
        else:
            output = summarize_frames(args.manifest, args.metric, skip_first=args.skip_first)
        print(json.dumps(output, indent=2, allow_nan=False))
    except (OSError, ValueError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
