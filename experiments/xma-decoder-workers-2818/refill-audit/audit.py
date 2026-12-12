#!/usr/bin/env python3
"""Verify and aggregate the eight published refill TSV inputs using the Python standard library."""

import argparse
import csv
import hashlib
import math
from pathlib import Path
from statistics import median


PLATFORMS = {"linux": "host", "wine": "x86_64-pc-windows-gnu"}
COMMITS = {
    "base": "3c34ea6766d01a0a26b62dc8885d373018df0b37",
    "head": "f4fa1c2935aa227a7937ca6d2d63e1b0e887b33c",
}
WORKERS = {"base": 1, "head": 2}
DIST = ("balanced", "even", "odd")
WORKLOADS = {
    "normal": (6, {f"{s}-12x4": (s, 16, 12, 4, 400) for s in DIST}),
    "busy": (6, {f"{s}-4x4": (s, 96, 4, 4, 300) for s in DIST}),
    "single": (6, {f"{s}-1x1": (s, 16, 1, 1, 400) for s in DIST}),
    "smoke": (1, {
        **{f"{s}-{r}x{b}": (s, 4, r, b, 12) for r, b in ((4, 4), (12, 4), (1, 1)) for s in DIST},
        "partial": ("balanced", 2, 3, 4, 12),
        "starved": ("starved", 2, 5, 2, 10),
    }),
}
METRICS = ("first_p50_ns", "first_p95_ns", "last_p50_ns", "last_p95_ns")
SUM_FIELDS = (
    "demand", "delivered", "missing", "slot_underruns", "underrun_ticks",
    "accepted_requests", "partial_requests", "paired_requests", "unpaired_requests",
    "accepted_blocks", "paired_blocks", "unpaired_blocks",
    "tail_published_blocks", "first_in_tail", "last_in_tail", "dispatch_late_at_least_period",
)
INT_FIELDS = SUM_FIELDS + (
    "round", "pair_position", "workers", "voices", "contexts", "ring", "batch", "ticks",
    "rate_hz", "requested_win_priority", "nominal_period_ns", "wall_ns", "process_cpu_ns",
    "rss_before_bytes", "rss_after_bytes", "lifetime_peak_rss_before_bytes",
    "lifetime_peak_rss_after_bytes", "preflight_pcm_bytes_per_voice", "dispatch_late_p50_ns",
    "dispatch_late_p95_ns", "dispatch_late_max_ns", "prefill_per_slot", "tail_last_publish_ns",
)


def need(condition, message):
    if not condition:
        raise ValueError(message)


def validate_run(row, platform, shape):
    scenario, voices, ring, batch, ticks = shape
    config = (row["scenario"], row["voices"], row["ring"], row["batch"], row["ticks"])
    need(config == shape, f"expected scenario/voices/ring/batch/ticks {shape}, got {config}")
    arm = row["arm"]
    need(arm in COMMITS and row["commit"] == COMMITS[arm], "wrong arm or commit")
    need(row["workers"] == WORKERS[arm], "unexpected worker count")
    need(row["target"] == PLATFORMS[platform], "unexpected target")
    need(row["contexts"] == 2 * voices and row["rate_hz"] == 48000, "unexpected APU setup")
    need(row["period_overridden"] == row["latency_hooks"] == row["audio_lock"] == "false", "unmatched probe options")
    need(row["requested_win_priority"] == 1 and row["raw"] == "true", "unexpected capture options")
    need(row["prefill_per_slot"] == ring and row["preflight_pcm_bytes_per_voice"] == 256 * min(8, ring), "invalid PCM preflight metadata")
    active = scenario != "starved"
    need(row["active"] == str(active).lower(), "unexpected playback mode")

    accepted, missing = row["accepted_blocks"], row["missing"]
    demand = voices * ticks * batch
    need(accepted == row["delivered"] and row["demand"] == demand == accepted + missing,
         "block accounting mismatch")
    requests, partial = row["accepted_requests"], row["partial_requests"]
    empty = voices * ticks - requests
    need(0 <= requests <= voices * ticks and 0 <= partial <= requests, "invalid request counts")
    need(requests <= accepted <= requests * min(ring, batch), "invalid accepted block bounds")
    need(row["slot_underruns"] == partial + empty, "invalid slot shortage counts")
    need(empty * batch + partial <= missing <= empty * batch + partial * (batch - 1),
         "missing blocks outside partial/empty bounds")
    need((row["slot_underruns"] + voices - 1) // voices <= row["underrun_ticks"] <= min(ticks, row["slot_underruns"]),
         "invalid shortage tick counts")
    paired_req, paired_blocks = row["paired_requests"], row["paired_blocks"]
    need((paired_req, paired_blocks) == ((requests, accepted) if active else (0, 0)),
         "active accepted work is missing pairings or a frozen control has a pairing")
    need(row["unpaired_requests"] == requests - paired_req and row["unpaired_blocks"] == accepted - paired_blocks,
         "unpaired work accounting mismatch")
    if not active:
        need(accepted == ring * voices and requests == voices * ((ring + batch - 1) // batch), "frozen ring control mismatch")
    if row["case"] == "partial":
        need(requests == partial, "over-capacity control accepted a full request")

    f50, f95, l50, l95 = (row[key] for key in METRICS)
    if paired_req:
        need(all(value is not None for value in (f50, f95, l50, l95)), "missing quantiles")
        need(0 <= f50 <= f95 and 0 <= l50 <= l95 and f50 <= l50 and f95 <= l95,
             "invalid first/last quantile order")
        if batch == 1:
            need((f50, f95) == (l50, l95), "one-block request must have identical first/last quantiles")
    else:
        need((f50, f95, l50, l95) == (None,) * 4, "unexpected quantiles without pairs")
    tail, first_tail, last_tail = (row[k] for k in ("tail_published_blocks", "first_in_tail", "last_in_tail"))
    need(0 <= first_tail <= last_tail <= paired_req and last_tail <= tail <= min(paired_blocks, last_tail * batch),
         "tail block/request accounting mismatch")
    need((tail == 0) == (row["tail_last_publish_ns"] == 0), "invalid final tail timestamp")

    period = batch * 128 * 10**9 // 48000
    expected_wall = ticks * batch * 128 * 10**9 // 48000
    late_50, late_95, late_max = (row[k] for k in ("dispatch_late_p50_ns", "dispatch_late_p95_ns", "dispatch_late_max_ns"))
    late_ticks = row["dispatch_late_at_least_period"]
    need(row["nominal_period_ns"] == period and row["wall_ns"] >= expected_wall, "invalid nominal or measured phase length")
    need(0 <= late_50 <= late_95 <= late_max and 0 <= late_ticks <= ticks and (late_max >= period) == (late_ticks > 0),
         "dispatch data inconsistent with nominal period")
    cpu_pct = float(row["process_cpu_pct"])
    cpu_expected = 100 * row["process_cpu_ns"] / row["wall_ns"]
    need(math.isfinite(cpu_pct) and abs(cpu_pct - cpu_expected) < 1e-6, "process CPU arithmetic mismatch")
    for end in ("before", "after"):
        need(0 < row[f"rss_{end}_bytes"] <= row[f"lifetime_peak_rss_{end}_bytes"], "RSS above lifetime peak")
    need(row["lifetime_peak_rss_before_bytes"] <= row["lifetime_peak_rss_after_bytes"], "lifetime RSS peak decreased")


def read_cell(root, platform, workload):
    rounds, cases = WORKLOADS[workload]
    dataset = f"{platform}-refill-{workload}"
    source = root / dataset / "summary.tsv"
    with source.open(newline="", encoding="utf-8") as handle:
        table = list(csv.DictReader(handle, delimiter="\t"))
    expected_keys = [(n, case, position) for n in range(1, rounds + 1) for case in cases for position in (1, 2)]
    need(len(table) == len(expected_keys), f"{dataset}: expected {len(expected_keys)} rows, got {len(table)}")
    rows = []
    for raw, expected in zip(table, expected_keys):
        key = f"{dataset}/{raw.get('round')}/{raw.get('case')}/{raw.get('arm')}"
        try:
            row = dict(raw)
            need(None not in row and all(value is not None for value in row.values()), "malformed TSV row")
            for field in INT_FIELDS:
                row[field] = int(row[field])
                need(row[field] >= 0, f"negative {field}")
            for field in METRICS:
                row[field] = None if row[field] == "NA" else int(row[field])
            number, case, position = expected
            order = "AB" if number % 2 else "BA"
            need((row["round"], row["case"], row["pair_position"]) == expected, f"expected scheduled key {expected}")
            expected_arm = ("base", "head")[position - 1] if order == "AB" else ("head", "base")[position - 1]
            need(row["arm"] == expected_arm, f"expected {order} order in round {number}")
            validate_run(row, platform, cases[case])
            rows.append(dict(dataset=dataset, platform=platform, workload=workload, order=order) | row)
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"{key}: {error}") from error
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    stamp = dict(dataset=dataset, rows=len(rows), pairs=len(rows) // 2, rounds=rounds, summary_sha256=digest)
    return rows, stamp


def add_delta(base, head):
    row = {key: base[key] for key in ("dataset", "platform", "workload", "case", "scenario", "round", "order", "voices", "ring", "batch", "ticks")}
    for field in ("demand", "accepted_blocks", "missing", "paired_requests", "tail_published_blocks",
                  "first_in_tail", "last_in_tail", "tail_last_publish_ns", "dispatch_late_p95_ns",
                  "dispatch_late_max_ns", "dispatch_late_at_least_period"):
        row[f"base_{field}"] = base[field]
        row[f"head_{field}"] = head[field]
    for field in METRICS:
        a, b = base[field], head[field]
        row[f"base_{field}"] = a
        row[f"head_{field}"] = b
        row[f"delta_{field}"] = b - a if a is not None and b is not None else None
        row[f"delta_{field[:-3]}_pct"] = 100 * (b - a) / a if a and b is not None else None
    return row


def pairs_for(rows):
    for index in range(0, len(rows), 2):
        pair = sorted(rows[index:index + 2], key=lambda row: row["arm"])
        base, head = pair
        need(base["arm"] == "base" and head["arm"] == "head", "incomplete matched pair")
        for key in ("dataset", "case", "round", "order", "voices", "ring", "batch", "ticks", "demand"):
            need(base[key] == head[key], f"mismatched paired {key}")
        yield add_delta(base, head)


def grouped_latency(pairs):
    for dataset in dict.fromkeys(row["dataset"] for row in pairs):
        chosen = [row for row in pairs if row["dataset"] == dataset]
        for case in dict.fromkeys(row["case"] for row in chosen):
            case_pairs = [row for row in chosen if row["case"] == case]
            for order in ("ALL", "AB", "BA"):
                selected = [row for row in case_pairs if order == "ALL" or row["order"] == order]
                if not selected:
                    continue
                sample = selected[0]
                key = {name: sample[name] for name in ("dataset", "platform", "workload", "case", "scenario", "voices", "ring", "batch", "ticks")}
                for metric in METRICS:
                    valid = [row for row in selected if row[f"delta_{metric}"] is not None]
                    diffs = [row[f"delta_{metric}"] for row in valid]
                    ratios = [row[f"delta_{metric[:-3]}_pct"] for row in valid if row[f"delta_{metric[:-3]}_pct"] is not None]
                    yield key | dict(
                        order=order, metric=metric, pairs=len(selected), pairs_with_metric=len(valid),
                        pairs_with_ratio=len(ratios), pairs_with_missing=sum(bool(row["base_missing"] or row["head_missing"]) for row in selected),
                        base_median_ns=median([row[f"base_{metric}"] for row in valid]) if valid else None,
                        head_median_ns=median([row[f"head_{metric}"] for row in valid]) if valid else None,
                        median_paired_delta_ns=median(diffs) if diffs else None,
                        min_paired_delta_ns=min(diffs, default=None), max_paired_delta_ns=max(diffs, default=None),
                        median_paired_delta_pct=median(ratios) if ratios else None,
                        head_lower=sum(x < 0 for x in diffs), head_equal=sum(x == 0 for x in diffs), head_higher=sum(x > 0 for x in diffs),
                    )


def coverage(runs):
    for dataset in dict.fromkeys(row["dataset"] for row in runs):
        chosen = [row for row in runs if row["dataset"] == dataset]
        for case in ("ALL", *dict.fromkeys(row["case"] for row in chosen)):
            case_rows = [row for row in chosen if case == "ALL" or row["case"] == case]
            for arm in ("BOTH", "base", "head"):
                selected = [row for row in case_rows if arm == "BOTH" or row["arm"] == arm]
                sample = selected[0]
                yield dict(dataset=dataset, platform=sample["platform"], workload=sample["workload"], case=case,
                           arm=arm, runs=len(selected), runs_with_missing=sum(row["missing"] > 0 for row in selected)) | {
                    field: sum(row[field] for row in selected) for field in SUM_FIELDS
                } | dict(
                    largest_run_dispatch_p95_ns=max(row["dispatch_late_p95_ns"] for row in selected),
                    worst_dispatch_ns=max(row["dispatch_late_max_ns"] for row in selected),
                    worst_tail_ns=max(row["tail_last_publish_ns"] for row in selected),
                    cpu_zero_runs=sum(row["process_cpu_ns"] == 0 for row in selected),
                    cpu_runs_off_10ms_grid=sum(row["process_cpu_ns"] % 10_000_000 != 0 for row in selected),
                )


SHORTFALL_COLUMNS = ("dataset", "case", "round", "order", "pair_position", "arm", "demand", "accepted_blocks", "missing",
               "slot_underruns", "underrun_ticks", "nominal_period_ns", "dispatch_late_p95_ns", "dispatch_late_max_ns",
               "dispatch_late_at_least_period", "paired_requests", "tail_published_blocks")


def timed_shortfalls(runs):
    columns = SHORTFALL_COLUMNS
    return [{key: row[key] for key in columns} for row in runs if row["workload"] != "smoke" and (row["missing"] or row["dispatch_late_at_least_period"])]


def tsv_value(value):
    if value is None:
        return "NA"
    return f"{value:.6f}" if isinstance(value, float) else value


def write(out, name, records, *, optional=False):
    rows = list(records)
    if optional and not rows:
        assert name == "timed_shortfalls.tsv"
        (out / name).write_text("\t".join(SHORTFALL_COLUMNS)+"\n", encoding="utf-8")
        return
    with (out / name).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows({key: tsv_value(value) for key, value in row.items()} for row in rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="directory containing the eight platform-refill-workload directories")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    runs, pairs, stamps = [], [], []
    try:
        for platform in PLATFORMS:
            for workload in WORKLOADS:
                rows, stamp = read_cell(args.root, platform, workload)
                runs.extend(rows)
                pairs.extend(pairs_for(rows))
                stamps.append(stamp)
    except (OSError, csv.Error, ValueError) as error:
        parser.exit(1, f"refill audit: {error}\n")

    args.out.mkdir(parents=True, exist_ok=True)
    write(args.out, "inputs.tsv", stamps)
    write(args.out, "per_run.tsv", runs)
    write(args.out, "matched_deltas.tsv", pairs)
    write(args.out, "latency_by_scenario.tsv", grouped_latency(pairs))
    write(args.out, "coverage.tsv", coverage(runs))
    write(args.out, "timed_shortfalls.tsv", timed_shortfalls(runs), optional=True)
    print(f"Validated {len(runs)} run summaries and {len(pairs)} matched pairs across {len(stamps)} cells")


if __name__ == "__main__":
    main()
