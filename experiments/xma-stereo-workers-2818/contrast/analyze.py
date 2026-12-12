#!/usr/bin/env python3
"""Validate one complete interleaved XMA factor TSV and derive paired effects."""

import argparse
from collections import Counter, defaultdict
import csv
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from itertools import permutations
import json
import math
from pathlib import Path
from statistics import median


PINS = {
    "A": "35746f06691f80007b0e9f7753aaadeacc196983",
    "B": "5857cebf8d2724876c358f0f852a1095c274a86e",
    "C": "3c34ea6766d01a0a26b62dc8885d373018df0b37",
    "D": "f4fa1c2935aa227a7937ca6d2d63e1b0e887b33c",
}
PLATFORMS = ("linux", "wine")
TARGETS = {"linux": "host", "wine": "x86_64-pc-windows-gnu"}
CELLS = (("plain", 16), ("refill", 96), ("plain", 96), ("refill", 16))
SHAPES = {16: (12, 400), 96: (4, 300)}
ORDERS = ("ABDC", "BCAD", "CDBA", "DACB")
ROUNDS = range(1, 13)
POSITION = range(1, 5)
BATCH = 4
RATE = 48_000
PERIOD_FLOOR_NS = BATCH * 64 * 10**9 // RATE
WINE_CPU_STEP_NS = 10_000_000
METRIC_UNITS = {
    "process_cpu_ns": "ns", "rss_after_bytes": "bytes", "missing": "blocks",
    "first_p50_ns": "ns", "first_p95_ns": "ns", "last_p50_ns": "ns", "last_p95_ns": "ns",
}
REFILL_METRICS = ("first_p50_ns", "first_p95_ns", "last_p50_ns", "last_p95_ns")
EFFECTS = {
    "workers_at_stock_decoder": ("A", "B"),
    "workers_at_avx2_decoder": ("C", "D"),
    "avx2_with_one_worker": ("A", "C"),
    "avx2_with_two_workers": ("B", "D"),
    "combined": ("A", "D"),
}
INTERACTION = "workers_by_avx2_interaction"

PREFIX = "platform kind round order position variant".split()
COMMON = """arm commit target scenario workers voices contexts ring batch ticks nominal_period_ns
period_overridden latency_hooks rate_hz channels audio_lock requested_win_priority wall_ns process_cpu_ns
process_cpu_pct rss_before_bytes rss_after_bytes lifetime_peak_rss_before_bytes
lifetime_peak_rss_after_bytes preflight_pcm_bytes_per_voice demand delivered missing slot_underruns
underrun_ticks dispatch_late_p50_ns dispatch_late_p95_ns dispatch_late_max_ns
dispatch_late_at_least_period""".split()
REFILL = """active raw prefill_per_slot accepted_requests partial_requests paired_requests
unpaired_requests accepted_blocks paired_blocks unpaired_blocks first_p50_ns first_p95_ns
last_p50_ns last_p95_ns tail_published_blocks first_in_tail last_in_tail tail_last_publish_ns""".split()
HEADER = PREFIX + COMMON + REFILL
NONINTEGER = {
    "arm", "commit", "target", "scenario", "period_overridden", "latency_hooks", "audio_lock", "process_cpu_pct",
    "active", "raw", *REFILL_METRICS,
}
COUNTS = ("demand", "delivered", "missing", "slot_underruns", "underrun_ticks", "dispatch_late_at_least_period",
          "accepted_requests", "partial_requests", "paired_requests", "paired_blocks", "tail_published_blocks")
SETTINGS = ("audio_lock", "requested_win_priority", "raw")


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def cell_key(row):
    return row["platform"], row["kind"], row["voices"]


def scheduled_order(platform, kind, voices, number):
    return ORDERS[(number - 1 + CELLS.index((kind, voices)) + 2 * PLATFORMS.index(platform)) % 4]


def integer(row, key):
    value = int(row[key])
    require(value >= 0 or key == "requested_win_priority", f"negative {key}")
    row[key] = value


def parse_row(raw):
    require(None not in raw and all(value is not None and value != "" for value in raw.values()), "malformed row")
    row = dict(raw)
    for key in ["round", "position"] + COMMON:
        if key not in NONINTEGER:
            integer(row, key)
    platform, kind, voices = cell_key(row)
    require(platform in PLATFORMS and (kind, voices) in CELLS, "unknown platform or cell")
    number, position = row["round"], row["position"]
    require(number in ROUNDS and position in POSITION, "round or position out of range")
    order = scheduled_order(platform, kind, voices, number)
    require(row["order"] == order, f"expected order {order} for this cell and round")
    variant = order[position - 1]
    require(row["variant"] == variant, f"position {position} of {order} requires variant {variant}")
    worker = variant in "BD"
    arm = "head" if worker else "base"
    ring, ticks = SHAPES[voices]
    require(row["arm"] == arm and row["commit"] == PINS[variant], "arm or source pin mismatch")
    require(row["target"] == TARGETS[platform] and row["scenario"] == "balanced", "wrong platform target or scenario")
    require(row["workers"] == 1 + worker and row["contexts"] == 2 * voices, "unexpected worker or context count")
    require((row["ring"], row["ticks"], row["batch"], row["rate_hz"]) == (ring, ticks, BATCH, RATE), "workload shape mismatch")
    require(row["channels"] == 2, "expected stereo")
    require(row["period_overridden"] == row["latency_hooks"] == "false", "unexpected period or decode observer")
    require(row["audio_lock"] in ("true", "false") and -2 <= row["requested_win_priority"] <= 2, "invalid runtime settings")
    require(row["preflight_pcm_bytes_per_voice"] == 256 * min(ring, 8), "unexpected PCM preflight byte count")
    validate_common(row)
    if kind == "refill":
        validate_refill(row)
    else:
        require(all(row[field] == "NA" for field in REFILL), "plain run carries refill fields")
        row.update(dict.fromkeys(REFILL))
    return row


def validate_common(row):
    ticks, voices = row["ticks"], row["voices"]
    demand, delivered, missing = (row[key] for key in ("demand", "delivered", "missing"))
    require(demand == ticks * voices * BATCH == delivered + missing, "demand or delivery arithmetic mismatch")
    hit_ticks, hit_slots = (row[key] for key in ("underrun_ticks", "slot_underruns"))
    require(0 <= hit_ticks <= ticks and hit_ticks <= hit_slots <= voices * hit_ticks, "invalid shortage tick or slot counts")
    require(hit_slots <= missing <= hit_slots * BATCH, "missing blocks disagree with shortage counts")
    require(row["nominal_period_ns"] == PERIOD_FLOOR_NS and row["wall_ns"] >= ticks * BATCH * 64 * 10**9 // RATE,
            "phase ended before its nominal last tick or uses a different period")
    p50, p95, maximum, late = (row[key] for key in ("dispatch_late_p50_ns", "dispatch_late_p95_ns", "dispatch_late_max_ns", "dispatch_late_at_least_period"))
    require(p50 <= p95 <= maximum and late <= ticks and (maximum >= PERIOD_FLOOR_NS) == (late > 0), "inconsistent dispatch clock fields")
    cpu = Decimal(row["process_cpu_pct"])
    expected = Decimal(100) * row["process_cpu_ns"] / row["wall_ns"]
    require(cpu.is_finite() and abs(cpu - expected) <= Decimal("0.000001"), "process CPU percentage arithmetic mismatch")
    for edge in ("before", "after"):
        require(0 < row[f"rss_{edge}_bytes"] <= row[f"lifetime_peak_rss_{edge}_bytes"], "RSS out of bounds")
    require(row["lifetime_peak_rss_before_bytes"] <= row["lifetime_peak_rss_after_bytes"], "lifetime peak RSS decreased")


def validate_refill(row):
    require(row["active"] == "true" and row["raw"] in ("true", "false"), "invalid refill mode")
    for key in REFILL:
        if key in REFILL_METRICS:
            if row[key] == "NA":
                row[key] = None
            else:
                integer(row, key)
        elif key not in NONINTEGER:
            integer(row, key)
    demand_slots = row["voices"] * row["ticks"]
    requests, partial = row["accepted_requests"], row["partial_requests"]
    require(0 <= partial <= requests <= demand_slots, "invalid accepted or partial requests")
    empty = demand_slots - requests
    require(row["slot_underruns"] == empty + partial, "refill partial and empty request counts disagree with shortages")
    require(empty * BATCH + partial <= row["missing"] <= empty * BATCH + partial * (BATCH - 1), "refill missing blocks outside request bounds")
    paired = row["paired_blocks"]
    require(row["delivered"] == row["accepted_blocks"] == paired and requests <= paired <= requests * BATCH,
            "accepted and paired block accounting mismatch")
    require(row["paired_requests"] == requests and row["unpaired_requests"] == row["unpaired_blocks"] == 0,
            "an accepted refill request is unpaired")
    require(row["prefill_per_slot"] == row["ring"], "refill per-slot prefill mismatch")
    f50, f95, l50, l95 = (row[key] for key in REFILL_METRICS)
    if requests:
        require(None not in (f50, f95, l50, l95), "missing percentiles for paired requests")
        require(f50 <= f95 <= l95 and f50 <= l50 <= l95, "invalid endpoint percentile ordering")
    else:
        require((f50, f95, l50, l95) == (None,) * 4, "percentiles without paired requests")
    first, last, blocks = (row[key] for key in ("first_in_tail", "last_in_tail", "tail_published_blocks"))
    require(first <= last <= requests and last <= blocks <= min(last * BATCH, paired), "invalid tail pairing counts")
    require((blocks > 0) == (row["tail_last_publish_ns"] > 0), "invalid tail endpoint")


def load(handle):
    reader = csv.DictReader(handle, delimiter="\t")
    require(reader.fieldnames == HEADER, "header does not match the factor TSV schema")
    groups = defaultdict(lambda: defaultdict(dict))
    for line, raw in enumerate(reader, 2):
        try:
            row = parse_row(raw)
            group = groups[cell_key(row)][row["round"]]
            require(row["variant"] not in group, "duplicate variant in this cell and round")
            group[row["variant"]] = row
        except (ValueError, TypeError, InvalidOperation) as failure:
            raise ValueError(f"line {line}: {failure}") from failure
    for platform in PLATFORMS:
        for kind, voices in CELLS:
            cell = (platform, kind, voices)
            rounds = groups.get(cell, {})
            for number in ROUNDS:
                absent = set(PINS) - rounds.get(number, {}).keys()
                require(not absent, f"missing {' '.join(sorted(absent))}: {platform} {kind} {voices} voices round {number}")
            rows = [row for pair in rounds.values() for row in pair.values()]
            for setting in SETTINGS:
                require(len({row[setting] for row in rows}) == 1, f"{setting} changes within {cell}")
    return groups


def effect_row(metric, positions, values, effect):
    if effect == INTERACTION:
        a, b, c, d = values
        delta = d - c - b + a if None not in values else None
        geometry = (a * d, b * c) if metric != "missing" and all(x is not None and x > 0 for x in values) else None
        return dict(effect=effect, position_case="sequence", contrast_from=None, contrast_to=None, delta=delta), geometry
    left, right = EFFECTS[effect]
    a, b = values[ord(left) - ord("A")], values[ord(right) - ord("A")]
    delta = b - a if a is not None and b is not None else None
    geometry = (b, a) if metric != "missing" and a and b is not None else None
    order_case = "candidate_first" if positions[right] < positions[left] else "candidate_second"
    return dict(effect=effect, position_case=order_case, contrast_from=a, contrast_to=b, delta=delta), geometry


def blocks(groups):
    for platform in PLATFORMS:
        for kind, voices in CELLS:
            cell = (platform, kind, voices)
            ring, ticks = SHAPES[voices]
            metrics = ("process_cpu_ns", "rss_after_bytes", "missing") if kind == "plain" else ("rss_after_bytes", "missing", *REFILL_METRICS)
            for number in ROUNDS:
                block = groups[cell][number]
                positions = {arm: block[arm]["position"] for arm in PINS}
                common = dict(platform=platform, kind=kind, voices=voices, ring=ring, ticks=ticks,
                              round=number, order=block["A"]["order"])
                for metric in metrics:
                    values = tuple(block[arm][metric] for arm in PINS)
                    info = common | dict(metric=metric, unit=METRIC_UNITS[metric], **dict(zip(PINS, values)))
                    for effect in (*EFFECTS, INTERACTION):
                        record, factors = effect_row(metric, positions, values, effect)
                        numerator, denominator = factors if factors is not None else (None, None)
                        ratio = numerator / denominator if factors is not None else None
                        yield info | record | dict(ratio_numerator=numerator, ratio_denominator=denominator, ratio=ratio,
                                                   change_pct=100 * (ratio - 1) if ratio is not None and effect != INTERACTION else None)


def summarize(records):
    delta = [r["delta"] for r in records if r["delta"] is not None]
    ratio_rows = [r for r in records if r["ratio"] is not None]
    ratios = [r["ratio"] for r in ratio_rows]
    logs = [math.log(ratio) for ratio in ratios if ratio > 0]
    pct = [r["change_pct"] for r in records if r["change_pct"] is not None]
    froms = [r["contrast_from"] for r in records if r["delta"] is not None and r["contrast_from"] is not None]
    tos = [r["contrast_to"] for r in records if r["delta"] is not None and r["contrast_to"] is not None]
    ratio_sign = [r["ratio_numerator"] - r["ratio_denominator"] for r in ratio_rows]
    return dict(
        blocks=len(records), blocks_with_delta=len(delta),
        from_median=median(froms) if froms else None, to_median=median(tos) if tos else None,
        delta_median=median(delta) if delta else None, delta_min=min(delta, default=None), delta_max=max(delta, default=None),
        lower=sum(x < 0 for x in delta), equal=sum(x == 0 for x in delta), higher=sum(x > 0 for x in delta),
        paired_pct_median=median(pct) if pct else None,
        ratio_blocks=len(ratios), ratio_median=median(ratios) if ratios else None,
        ratio_below_one=sum(x < 0 for x in ratio_sign), ratio_equal_one=sum(x == 0 for x in ratio_sign), ratio_above_one=sum(x > 0 for x in ratio_sign),
        positive_ratio_blocks=len(logs), positive_ratio_geomean=math.exp(math.fsum(logs) / len(logs)) if logs else None,
    )


def contrasts(rows):
    fields = ("platform", "kind", "voices", "ring", "ticks", "metric", "unit", "effect")
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row[key] for key in fields)].append(row)
    for key, group in groups.items():
        identity = dict(zip(fields, key))
        name = identity["effect"]
        if name == INTERACTION:
            strata = {order: [r for r in group if r["order"] == order] for order in ORDERS}
        else:
            strata = {place: [r for r in group if r["position_case"] == place] for place in ("candidate_first", "candidate_second")}
        for label, values in {"ALL": group, **strata}.items():
            yield identity | dict(stratum=label) | summarize(values)


def coverage(groups):
    for platform in PLATFORMS:
        for kind, voices in CELLS:
            block = groups[(platform, kind, voices)]
            ring, ticks = SHAPES[voices]
            for arm in PINS:
                rows = [block[number][arm] for number in ROUNDS]
                count = {key: sum(r[key] for r in rows) if rows[0][key] is not None else None for key in COUNTS}
                grid = [row["process_cpu_ns"] for row in rows] if platform == "wine" and kind == "plain" else []
                yield dict(platform=platform, kind=kind, voices=voices, ring=ring, ticks=ticks, variant=arm, commit=PINS[arm],
                           runs=len(rows), audio_lock=rows[0]["audio_lock"], requested_win_priority=rows[0]["requested_win_priority"],
                           raw_refill_logged=rows[0]["raw"], runs_with_missing=sum(r["missing"] > 0 for r in rows),
                           worst_dispatch_ns=max(r["dispatch_late_max_ns"] for r in rows),
                           wine_plain_cpu_zero_runs=sum(cpu == 0 for cpu in grid) if grid else None,
                           wine_plain_cpu_off_10ms_grid=sum(cpu % WINE_CPU_STEP_NS != 0 for cpu in grid) if grid else None) | count


def design(groups):
    for platform in PLATFORMS:
        for kind, voices in CELLS:
            orders = [groups[(platform, kind, voices)][number]["A"]["order"] for number in ROUNDS]
            order_counts = Counter(orders)
            transitions = Counter(pair for order in orders for pair in zip(order, order[1:]))
            require(order_counts == dict.fromkeys(ORDERS, 3), "sequence design is not balanced")
            require(transitions == dict.fromkeys(permutations(PINS, 2), 3), "first-order adjacency design is not balanced")
            for variant in PINS:
                positions = Counter(order.index(variant) + 1 for order in orders)
                require(positions == dict.fromkeys(POSITION, 3), "position design is not balanced")
                yield dict(platform=platform, kind=kind, voices=voices, variant=variant,
                           **{f"position_{i}": positions[i] for i in POSITION},
                           **{f"sequence_{order}": order_counts[order] for order in ORDERS},
                           **{f"after_{prev}": transitions[prev, variant] for prev in PINS})


def printable(value):
    if value is None:
        return "NA"
    return f"{value:.9f}" if isinstance(value, float) else value


def tsv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows({key: printable(value) for key, value in row.items()} for row in rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        with args.input.open(newline="", encoding="utf-8") as handle:
            groups = load(handle)
        per_block = list(blocks(groups))
        tables = {"blocks": per_block, "contrasts": list(contrasts(per_block)),
                  "coverage": list(coverage(groups)), "design": list(design(groups))}
        digest = sha256(args.input.read_bytes()).hexdigest()
    except (ValueError, OSError, csv.Error) as failure:
        parser.exit(1, f"factor audit: {failure}\n")
    args.out.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        tsv(args.out / f"{name}.tsv", rows)
    run = dict(input_sha256=digest, platform_cells=len(groups), blocks_per_cell=len(ROUNDS),
               rows=len(groups) * len(ROUNDS) * len(PINS), pinned_source=PINS)
    (args.out / "validation.json").write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
    print(f"Validated {run['rows']} process rows across {run['platform_cells']} cells and wrote {len(tables)} tables.")


if __name__ == "__main__":
    main()
