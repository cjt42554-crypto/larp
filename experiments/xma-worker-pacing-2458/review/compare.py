#!/usr/bin/env python3
"""Compare the two XMA experiment series from their TSV and JSON records."""

import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
from statistics import median


PLATFORMS = ("linux", "wine")
CASES = ("balanced", "even", "odd")
SHAPES = ("normal", "busy", "single")
STATIC = (
    "pair_position", "scenario", "commit", "target", "workers", "voices", "contexts", "ring",
    "batch", "ticks", "nominal_period_ns", "period_overridden", "latency_hooks", "rate_hz", "audio_lock",
    "requested_win_priority", "preflight_pcm_bytes_per_voice", "demand", "active", "raw", "prefill_per_slot",
)
COMMITS = {"base": "0605797f0bc087caba53f2f2488270c45a0731d1", "head": "3535caa608a11ef59cd2a14df3d3b118c0566f84"}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    need(rows and all(None not in row and all(value is not None for value in row.values()) for row in rows),
         f"empty or malformed table {path.name}")
    return rows


def indexed(rows, fields):
    result = {tuple(row[k] for k in fields): row for row in rows}
    need(len(result) == len(rows), f"duplicate {fields} key")
    return result


def data(root):
    measured = root / "measurements"
    return measured if measured.is_dir() else root


def policy(root):
    return root / "idle" if (root / "idle/receipts").is_dir() else root / "policy"


def style(value):
    if value is None:
        return "NA"
    return f"{value:.6f}" if isinstance(value, float) else value


def write(root, name, rows):
    need(rows, f"no rows for {name}")
    with (root / name).open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows({key: style(value) for key, value in row.items()} for row in rows)


def summarize(pairs):
    values = [(a, b) for a, b in pairs if a is not None and b is not None]
    differences = [b - a for a, b in values]
    percent = [100 * (b - a) / a for a, b in values if a]
    return dict(
        pairs=len(values), base_median=median(a for a, _ in values) if values else None,
        head_median=median(b for _, b in values) if values else None,
        paired_delta=median(differences) if differences else None, paired_pct=median(percent) if percent else None,
        low_delta=min(differences, default=None), high_delta=max(differences, default=None),
        lower=sum(value < 0 for value in differences), equal=sum(value == 0 for value in differences),
        higher=sum(value > 0 for value in differences),
    )


def val(row, field):
    return None if row[field] == "NA" else int(row[field])


def report_metric(identity, first, second):
    return identity | {
        f"{name}_{key}": value
        for name, pairs in (("original", first), ("repeat", second))
        for key, value in summarize(pairs).items()
    }


def verify_pairs(rows, number, position, arm, case, arms, offset):
    pairs = defaultdict(dict)
    for row in rows:
        n = int(row[number])
        order = arms if n % 2 else arms[::-1]
        index = int(row[position]) - offset
        need(n > 0 and index in (0, 1) and row[arm] == order[index], "bad alternating AB/BA schedule")
        pair = pairs[row[case], n]
        need(row[arm] not in pair, "duplicate arm in matched pair")
        pair[row[arm]] = row
    need(all(set(pair) == set(arms) for pair in pairs.values()), "incomplete matched pair")
    return pairs


def identity(first, repeat):
    roots = (
        ("pacing", data(first) / "bin", data(repeat) / "bin", 12),
        ("reactivation", data(first) / "resume-bin", data(repeat) / "resume-bin", 8),
        ("idle_policy", policy(first) / "receipts", policy(repeat) / "receipts", 4),
    )
    rows = []
    for kind, a, b, count in roots:
        a_keys = {path.relative_to(a) for path in a.rglob("*.json")}
        b_keys = {path.relative_to(b) for path in b.rglob("*.json")}
        need(a_keys == b_keys and len(a_keys) == count, f"unexpected {kind} receipt layout")
        for key in sorted(a_keys):
            left = json.loads((a / key).read_text(encoding="utf-8"))
            right = json.loads((b / key).read_text(encoding="utf-8"))
            changes = sorted(field for field in left.keys() | right.keys() if left.get(field) != right.get(field))
            need(set(changes) <= {"binary_sha256", "build_affinity"}, f"source or settings differ for {key}")
            rows.append(dict(group=kind, receipt=key.as_posix(), commit=left["commit"],
                             changed_fields=",".join(changes) or "none", same_source_fields="true",
                             original_binary_sha256=left["binary_sha256"], repeat_binary_sha256=right["binary_sha256"],
                             original_build_cpus=",".join(map(str, left.get("build_affinity", []))) or "NA",
                             repeat_build_cpus=",".join(map(str, right.get("build_affinity", []))) or "NA"))
    return rows


def coverage(label, dataset, rows):
    for scope in ("ALL", *dict.fromkeys(row["case"] for row in rows)):
        cases = [row for row in rows if scope == "ALL" or row["case"] == scope]
        for arm in ("BOTH", "base", "head"):
            group = [row for row in cases if arm == "BOTH" or row["arm"] == arm]
            yield dict(series=label, dataset=dataset, case=scope, arm=arm, runs=len(group), runs_with_missing=sum(int(row["missing"]) != 0 for row in group)) | {
                key: sum(int(row.get(key, "0")) for row in group)
                for key in ("demand", "delivered", "missing", "slot_underruns", "underrun_ticks", "dispatch_late_at_least_period",
                            "paired_requests", "paired_blocks", "unpaired_blocks", "tail_published_blocks")
            }


def read_pacing(first, repeat):
    metrics, delivery, exceptions = [], [], []
    all_runs = 0
    for platform in PLATFORMS:
        suites = [
            *((f"{platform}-{s}-plain", s, "plain", ("process_cpu_ns", "rss_after_bytes")) for s in SHAPES),
            *((f"{platform}-{s}-latency", s, "decode", ("decode_to_ring_p95_ns",)) for s in SHAPES[:2]),
            *((f"{platform}-refill-{s}", s, "refill", ("first_p95_ns", "last_p95_ns")) for s in SHAPES),
            (f"{platform}-refill-smoke", "smoke", "refill", ()),
            (f"smoke-{platform}-plain", "smoke", "plain", ()),
            (f"smoke-{platform}-latency", "smoke", "decode", ()),
        ]
        for name, shape, suite, fields in suites:
            tables = [read(data(root) / name / "summary.tsv") for root in (first, repeat)]
            indices = [indexed(rows, ("round", "case", "arm")) for rows in tables]
            need(indices[0].keys() == indices[1].keys(), f"run keys differ for {name}")
            all_runs += len(tables[0])
            for key, old in indices[0].items():
                fresh = indices[1][key]
                need(all(old.get(field) == fresh.get(field) for field in STATIC), f"settings differ for {name}/{key}")
            paired = []
            for label, rows in zip(("original", "repeat"), tables):
                paired.append(verify_pairs(rows, "round", "pair_position", "arm", "case", ("base", "head"), 1))
                for row in rows:
                    need(int(row["delivered"]) + int(row["missing"]) == int(row["demand"]), f"block accounting in {name}")
                    need(row["commit"] == COMMITS[row["arm"]], f"wrong revision in {name}")
                    if suite == "refill" and row["active"] == "true":
                        need(row["paired_blocks"] == row["delivered"] and row["unpaired_blocks"] == "0", f"unpaired active blocks in {name}")
                    if shape != "smoke" and (int(row["missing"]) or int(row["dispatch_late_at_least_period"])):
                        wanted = ("round", "pair_position", "case", "arm", "demand", "delivered", "missing", "slot_underruns",
                                  "underrun_ticks", "dispatch_late_max_ns", "dispatch_late_at_least_period", "partial_requests", "paired_blocks")
                        exceptions.append(dict(series=label, dataset=name, order="AB" if int(row["round"]) % 2 else "BA") | {
                            key: row.get(key, "NA") for key in wanted
                        })
                delivery.extend(coverage(label, name, rows))
            expected = 1 if shape == "smoke" else 12 if shape == "single" and suite == "plain" else 6
            cases = dict.fromkeys(case for case, _ in paired[0])
            need(set(paired[0]) == {(case, n) for case in cases for n in range(1, expected + 1)}, f"incomplete rounds in {name}")
            for case in cases:
                for field in fields:
                    for order in ("ALL", "AB", "BA"):
                        rounds = [n for n in range(1, expected + 1) if order == "ALL" or (n % 2) == (order == "AB")]
                        measures = [[(val(pairs[case, n]["base"], field), val(pairs[case, n]["head"], field)) for n in rounds] for pairs in paired]
                        metrics.append(report_metric(dict(platform=platform, workload=shape, suite=suite, case=case, order=order, metric=field), *measures))
    need(all_runs == 764, f"expected 764 pacing and smoke rows per series, got {all_runs}")
    return metrics, delivery, exceptions


def read_idle(first, repeat):
    result = []
    for platform in PLATFORMS:
        tables = []
        for root in (first, repeat):
            stock = policy(root)
            rows = read(stock / platform / "samples.tsv")
            tables.append(verify_pairs(rows, "round", "position", "version", "scenario", ("current", "inactive"), 0))
            for row in rows:
                target = "host" if platform == "linux" else "x86_64-pc-windows-gnu"
                receipt = stock / "receipts" / row["version"] / f"head-plain-{target}.json"
                meta = json.loads(receipt.read_text(encoding="utf-8"))
                need(row["binary_sha256"] == meta["binary_sha256"], "idle row digest differs from its build receipt")
                need(row["scenario"] in ("idle", *CASES) and row["workers"] == "2" and row["ticks"] == "400" and row["voices"] == "16" and row["ring"] == "12" and row["batch"] == "4", "idle workload drift")
                need(row["missing"] == "0" and row["demand"] == row["delivered"], "idle policy workload shortfall")
            need(len(rows) == 48, "missing idle policy runs")
        for case in ("idle", *CASES):
            for field in ("process_cpu_ns", "rss_after_bytes", "smaller", "larger"):
                if platform == "wine" and field in ("smaller", "larger"):
                    continue
                pairs = [[(val(r[case, n]["current"], field), val(r[case, n]["inactive"], field)) for n in range(1, 7)] for r in tables]
                result.append(report_metric(dict(platform=platform, case=case, metric=field), *pairs))
    return result


def nearest(samples, percentile):
    return sorted(samples)[(len(samples) * percentile + 99) // 100 - 1]


def read_restart(first, repeat):
    results, claims = [], []
    arms = ("control", "candidate")
    for platform in PLATFORMS:
        latency = [read(data(root) / f"resume-{platform}-latency" / "samples.tsv") for root in (first, repeat)]
        keys = [indexed(rows, ("repeat", "variant", "placement", "epoch", "slot")) for rows in latency]
        need(len(keys[0]) == 4896 and keys[0].keys() == keys[1].keys(), "reactivation coverage differs")
        for key, row in keys[0].items():
            need(all(row[field] == keys[1][key][field] for field in ("position", "stage", "owner", "ordinal", "idle_requested_ns")), "reactivation schedule differs")
        by_run = []
        for rows in latency:
            series = defaultdict(list)
            for row in rows:
                series[row["placement"], row["stage"], int(row["repeat"]), row["variant"]].append(int(row["enable_to_first_pcm_ns"]))
                order = arms if int(row["repeat"]) % 2 else arms[::-1]
                need(row["variant"] == order[int(row["position"]) - 1], "reactivation arm order mismatch")
            by_run.append(series)
        for placement in CASES:
            for stage, expected in (("cold-first", 1), ("prime-other", 1), ("warm-first", 2), ("resume", 98)):
                all_values = [[[series[placement, stage, n, arm] for arm in arms] for n in range(1, 9)] for series in by_run]
                need(all(len(values) == expected for experiment in all_values for pair in experiment for values in pair), "unexpected reactivation sample count")
                for pct in (50, 95):
                    paired = [[(nearest(a, pct), nearest(b, pct)) for a, b in experiment] for experiment in all_values]
                    row = report_metric(dict(platform=platform, placement=placement, stage=stage, rank=pct, samples_per_process=expected), *paired)
                    for label, experiment in zip(("original", "repeat"), all_values):
                        row[f"{label}_candidate_max_ns"] = max(max(b) for _, b in experiment)
                        row[f"{label}_control_max_ns"] = max(max(a) for a, _ in experiment)
                    results.append(row)
        for label, root in zip(("original", "repeat"), (first, repeat)):
            by_placement = defaultdict(int)
            extra_claims = defaultdict(int)
            for row in read(data(root) / f"resume-{platform}-audit" / "wake-audit.tsv"):
                if row["stage"] in ("warm-first", "resume"):
                    expected = {"balanced": (1, 1), "even": (1, 0), "odd": (0, 1)}[row["placement"]]
                    observed = (int(row["owner0"]), int(row["owner1"]))
                    need(min(observed) >= 0 and tuple(int(value > 0) for value in observed) == expected,
                         "wake claims did not match the expected owner set")
                    key = row["placement"], row["variant"]
                    by_placement[key] += 1
                    extra_claims[key] += observed != expected
            need(set(by_placement) == {(case, arm) for case in CASES for arm in arms} and set(by_placement.values()) == {48}, "incomplete warm wake audit batches")
            for (placement, variant), batches in sorted(by_placement.items()):
                claims.append(dict(series=label, platform=platform, placement=placement, variant=variant,
                                   warm_batches=batches, batches_with_extra_targeted_claim=extra_claims[placement, variant]))
    return results, claims


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("repeat", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    first, repeat, out = (item.resolve() for item in (args.original, args.repeat, args.out))
    if any(out.is_relative_to(source) for source in (first, repeat)):
        parser.error("choose an output outside both input trees")
    receipts = identity(first, repeat)
    metrics, delivery, exceptions = read_pacing(first, repeat)
    idle = read_idle(first, repeat)
    restart, claims = read_restart(first, repeat)
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("identity", receipts), ("pacing-metrics", metrics), ("delivery", delivery), ("timed-exceptions", exceptions),
                       ("idle-policy", idle), ("reactivation", restart), ("wake-claims", claims)):
        write(out, f"{name}.tsv", rows)
    print("Compared 24 build receipts, 764 pacing and smoke runs per series, idle policy and reactivation records")


if __name__ == "__main__":
    main()
