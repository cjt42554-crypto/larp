#!/usr/bin/env python3
"""Validate raw integer captures and report paired CPU changes and wall-time tails."""
import argparse
from collections import defaultdict
import csv
from dataclasses import dataclass
import math
from pathlib import Path
from statistics import median
from capture import CASES, WINDOWS, CPU_FIELDS, POLL_FIELDS, CALL_FIELDS, CLOCK_FIELDS, KERNEL_FIELDS


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def rows(path, fields):
    with path.open(newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        require(tuple(reader.fieldnames) == fields, f"Incorrect schema in {path.name}")
        yield from reader


def rounded(value):
    return round(value)


def percentile(values, proportion):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(proportion * len(ordered)) - 1)]


@dataclass(frozen=True)
class Case:
    polls: int
    messages: int
    elapsed: int
    poll_cpu: int
    wnd_cpu: int

    def metric(self, name):
        count = self.polls
        if name == "poll_cpu":
            return self.poll_cpu / count
        if name == "wnd_cpu":
            return self.wnd_cpu / count
        return (self.wnd_cpu + self.poll_cpu) / count


def indexes(row):
    pair = int(row["pair"])
    order, role = row["order"], row["role"]
    require(pair > 0 and role in "AB" and len(role) == 1, "Invalid pair or role")
    require(order == ("AB" if pair % 2 else "BA"), "Unexpected A/B order")
    return pair, order, role


def report(folder, output):
    dataset = {}
    clockdata = {}
    cal, = rows(folder / "kernel_clock.tsv", KERNEL_FIELDS)
    resolutions = [int(cal[f]) for f in KERNEL_FIELDS]
    require(len(resolutions) == 4 and all(n > 0 for n in resolutions)
            and 0.97 < resolutions[2] / resolutions[3] < 1.03, "Unreliable scheduler CPU clock")

    for row in rows(folder / "wine_clock.tsv", CLOCK_FIELDS):
        n, _, role = indexes(row)
        require((n, role) not in clockdata, "Duplicate Wine clock sample")
        clockdata[n, role] = [int(row[f]) for f in CLOCK_FIELDS[3:]]
        qpc_min, qpc_med, win_step, cpu_ns = clockdata[n, role]
        require(qpc_min > 0 and qpc_med >= 0 and 0 < win_step <= cpu_ns, "Bad Wine clock sample")

    for row in rows(folder / "cpu.tsv", CPU_FIELDS):
        n, _, role = indexes(row)
        window, scenario = row["window"], row["case"]
        key = n, role, window, scenario
        require(key not in dataset and window in WINDOWS and scenario in CASES, "Invalid CPU sample key")
        c = Case(*(int(row[f]) for f in CPU_FIELDS[5:10]))
        require(c.polls >= 32 and c.polls % 8 == 0 and c.messages == (c.polls // 4 if scenario == "movement" else 0),
                "Event density does not match the fixed schedule")
        require(c.polls * 8_000_000 <= c.elapsed <= c.polls * 9_000_000
                and c.poll_cpu > 0 and c.wnd_cpu > 0 and c.poll_cpu + c.wnd_cpu < c.elapsed,
                "Invalid clock reading")
        dataset[key] = c

    num_pairs = max(k[0] for k in dataset)
    require(num_pairs >= 2 and num_pairs % 2 == 0, "Incomplete pairs")
    pairs = range(1, num_pairs + 1)
    wanted = {(n, r, w, c) for n in pairs for r in "AB" for w in WINDOWS for c in CASES}
    require(set(dataset) == wanted and set(clockdata) == {(n, r) for n in pairs for r in "AB"},
            "Pair matrix is incomplete")
    counts = {c.polls for c in dataset.values()}
    require(len(counts) == 1, "Capture changed its tick count between scenarios")

    per_poll = defaultdict(dict)
    per_call = defaultdict(dict)
    for fields, incoming, destination in ((POLL_FIELDS, "poll.tsv", per_poll), (CALL_FIELDS, "wndproc.tsv", per_call)):
        for row in rows(folder / incoming, fields):
            n, _, role = indexes(row)
            key = n, role, row["window"], row["case"]
            i = int(row["sample"])
            require(key in dataset and i >= 0 and i not in destination[key], "Invalid wall sample key")
            values = tuple(int(row[f]) for f in fields[6:])
            require(values and min(values) >= 0, "Invalid wall duration")
            destination[key][i] = values

    for key, c in dataset.items():
        require(set(per_poll[key]) == set(range(c.polls)) and set(per_call[key]) == set(range(c.messages)),
                "Missing polls or dispatched messages")
        require(any(v[0] > 0 for v in per_poll[key].values()), "No nonzero QPC poll sample")
        if c.messages:
            require(any(v[0] > 0 for v in per_call[key].values()), "No nonzero QPC callback duration")

    def writer(name, header):
        handle = (output / name).open("w", newline="")
        out = csv.writer(handle, delimiter="\t", lineterminator="\n")
        out.writerow(header)
        return handle, out

    handle, cpu = writer("cpu_summary.tsv", (
        "window", "case", "metric", "pairs", "a_median_ns_per_poll", "b_median_ns_per_poll",
        "a_p95_ns_per_poll", "b_p95_ns_per_poll", "median_paired_b_minus_a_ns", "paired_change_pct",
        "paired_change_q1_pct", "paired_change_q3_pct", "ab_median_change_pct", "ba_median_change_pct",
        "pairs_b_lower",
    ))
    with handle:
        for w in WINDOWS:
            for c in CASES:
                for metric in ("poll_cpu", "wnd_cpu", "combined_cpu"):
                    a = [dataset[i, "A", w, c].metric(metric) for i in pairs]
                    b = [dataset[i, "B", w, c].metric(metric) for i in pairs]
                    changes = [100 * (y / x - 1) for x, y in zip(a, b)]
                    differ = [y - x for x, y in zip(a, b)]
                    cpu.writerow((w, c, metric, num_pairs, rounded(median(a)), rounded(median(b)),
                                  rounded(percentile(a, .95)), rounded(percentile(b, .95)),
                                  rounded(median(differ)), f"{median(changes):+.2f}",
                                  f"{percentile(changes, .25):+.2f}", f"{percentile(changes, .75):+.2f}",
                                  f"{median(changes[::2]):+.2f}", f"{median(changes[1::2]):+.2f}",
                                  sum(y < x for x, y in zip(a, b))))

    handle, wall = writer("wall_summary.tsv", (
        "window", "case", "role", "metric", "samples", "p50_ns", "p95_ns", "p99_ns", "max_ns",
        "zero_samples",
    ))
    with handle:
        for w in WINDOWS:
            for c in CASES:
                for role in "AB":
                    pooled = [v for i in pairs for v in per_poll[i, role, w, c].values()]
                    events = [v[0] for i in pairs for v in per_call[i, role, w, c].values()]
                    for label, data in (("host_keys_wall", [v[0] for v in pooled]),
                                        ("poll_start_late", [v[1] for v in pooled]),
                                        ("wndproc_wall", events)):
                        if not data:
                            continue
                        wall.writerow((w, c, role, label, len(data), percentile(data, .5),
                                       percentile(data, .95), percentile(data, .99), max(data),
                                       data.count(0)))
    handle, pacing = writer("pacing_summary.tsv", (
        "window", "role", "blocks", "median_block_wall_ns", "min_block_wall_ns",
        "max_block_wall_ns", "p50_event_step_ns", "p95_event_step_ns",
        "min_event_step_ns", "max_event_step_ns", "ticks_late_by_a_period",
    ))
    with handle:
        for w in WINDOWS:
            for role in "AB":
                elapsed, gaps, overdue = [], [], 0
                for i in pairs:
                    key = i, role, w, "movement"
                    c = dataset[key]
                    elapsed.append(c.elapsed)
                    samples = [per_poll[key][j][1] for j in range(c.polls)]
                    overdue += sum(ns >= 8_000_000 for ns in samples)
                    events = [j * 8_000_000 + samples[j] for j in range(0, c.polls, 4)]
                    gaps.extend(right - left for left, right in zip(events, events[1:]))
                require(min(gaps) > 0, "Observed event scheduling moved backwards")
                pacing.writerow((w, role, len(elapsed), rounded(median(elapsed)),
                                 min(elapsed), max(elapsed), percentile(gaps, .5),
                                 percentile(gaps, .95), min(gaps), max(gaps), overdue))

    print(f"Checked {num_pairs} paired trials, {len(dataset)} cases, "
          f"{sum(c.polls for c in dataset.values())} poll timings and "
          f"{sum(c.messages for c in dataset.values())} WndProc timings.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True)
    report(args.raw, args.output)
