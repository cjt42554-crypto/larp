#!/usr/bin/env python3
"""Independently check stereo factor captures and their paired P95 and CPU tables."""

import argparse
import csv
from collections import defaultdict
from fractions import Fraction
from pathlib import Path


PINS = dict(zip("ABCD", (
    "35746f06691f80007b0e9f7753aaadeacc196983",
    "5857cebf8d2724876c358f0f852a1095c274a86e",
    "3c34ea6766d01a0a26b62dc8885d373018df0b37",
    "f4fa1c2935aa227a7937ca6d2d63e1b0e887b33c",
)))
PLATFORMS = ("linux", "wine")
CELLS = (("plain", 16), ("refill", 96), ("plain", 96), ("refill", 16))
GEOMETRY = {16: (12, 400), 96: (4, 300)}
SEQUENCES = ("ABDC", "BCAD", "CDBA", "DACB")
EFFECTS = {
    "workers_at_stock_decoder": "AB",
    "workers_at_avx2_decoder": "CD",
    "avx2_with_one_worker": "AC",
    "avx2_with_two_workers": "BD",
    "combined": "AD",
}
METRICS = {"plain": ("process_cpu_ns",), "refill": ("first_p95_ns", "last_p95_ns")}
REFILL_ONLY = """active raw prefill_per_slot accepted_requests partial_requests paired_requests unpaired_requests
accepted_blocks paired_blocks unpaired_blocks first_p50_ns first_p95_ns last_p50_ns last_p95_ns
tail_published_blocks first_in_tail last_in_tail tail_last_publish_ns""".split()
RATE = 48_000
CHANNELS = 2
BYTES_PER_BLOCK = 256
I16_BYTES = 2
FRAMES_PER_BLOCK = BYTES_PER_BLOCK // (I16_BYTES * CHANNELS)
BATCH = 4
PERIOD = Fraction(BATCH * FRAMES_PER_BLOCK * 10**9, RATE)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def load(path):
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        require(reader.fieldnames and len(set(reader.fieldnames)) == len(reader.fieldnames),
                f"invalid header in {path.name}")
        rows = list(reader)
    require(all(None not in row and None not in row.values() for row in rows), f"malformed row in {path.name}")
    return rows


def schedule():
    for n in range(12):
        for host in ((0, 1) if n % 2 == 0 else (1, 0)):
            for cursor in range(4):
                cell = (cursor + n // 4 + 2 * host) % 4
                kind, voices = CELLS[cell]
                order = SEQUENCES[(n + cell + 2 * host) % 4]
                for position, variant in enumerate(order, 1):
                    yield PLATFORMS[host], kind, voices, n + 1, order, position, variant


def integer_fields(row, names):
    values = tuple(int(row[name]) for name in names.split())
    require(all(value >= 0 for value in values), f"negative value in {names}")
    return values


def check_run(row, expected):
    platform, kind, voices, n, order, position, variant = expected
    actual = (row["platform"], row["kind"], int(row["voices"]), int(row["round"]), row["order"],
              int(row["position"]), row["variant"])
    require(actual == expected, f"expected recorded sequence row {expected}, got {actual}")
    ring, ticks = GEOMETRY[voices]
    workers = 2 if variant in "BD" else 1
    target = "host" if platform == "linux" else "x86_64-pc-windows-gnu"
    arm = "base" if workers == 1 else "head"
    require((row["arm"], row["commit"], row["target"], row["scenario"]) == (arm, PINS[variant], target, "balanced"),
            "source, runtime or placement differs")
    require(integer_fields(row, "channels rate_hz ring ticks batch workers contexts") ==
            (CHANNELS, RATE, ring, ticks, BATCH, workers, 2 * voices), "stereo geometry or allocation differs")
    require(row["period_overridden"] == row["latency_hooks"] == "false" and row["audio_lock"] == "false"
            and row["requested_win_priority"] == "1", "unexpected capture mode")
    period, wall, pcm, cpu = integer_fields(row, "nominal_period_ns wall_ns preflight_pcm_bytes_per_voice process_cpu_ns")
    require(period == int(PERIOD) and wall >= int(ticks * PERIOD) and pcm == min(ring, 8) * BYTES_PER_BLOCK,
            "period, phase time or preflight PCM does not agree with stereo units")
    require(abs(Fraction(row["process_cpu_pct"]) - Fraction(100 * cpu, wall)) <= Fraction(1, 10**6),
            "process CPU time and percent disagree")

    demand, delivered, missing, slot_short, short_ticks = integer_fields(row, "demand delivered missing slot_underruns underrun_ticks")
    require(demand == voices * ticks * BATCH == delivered + missing, "demand and delivered blocks disagree")
    require(short_ticks <= ticks and short_ticks <= slot_short <= short_ticks * voices and slot_short <= missing <= slot_short * BATCH,
            "shortage counts disagree")
    p50, p95, maximum, late = integer_fields(row, "dispatch_late_p50_ns dispatch_late_p95_ns dispatch_late_max_ns dispatch_late_at_least_period")
    require(p50 <= p95 <= maximum and late <= ticks and (late > 0) == (maximum >= period), "invalid dispatch fields")
    if kind == "plain":
        require(all(row[name] == "NA" for name in REFILL_ONLY), "plain run carries refill data")
        return

    require(row["active"] == row["raw"] == "true" and int(row["prefill_per_slot"]) == ring, "refill setup differs")
    accepted, partial, paired, unpaired = integer_fields(row, "accepted_requests partial_requests paired_requests unpaired_requests")
    accepted_blocks, paired_blocks, unpaired_blocks = integer_fields(row, "accepted_blocks paired_blocks unpaired_blocks")
    require(voices <= accepted == paired <= voices * ticks and partial <= accepted and unpaired == unpaired_blocks == 0,
            "refill requests missing their paired outcome")
    empty = voices * ticks - accepted
    require(slot_short == empty + partial and empty * BATCH + partial <= missing <= empty * BATCH + partial * (BATCH - 1),
            "partial and empty requests do not explain deficits")
    require(accepted <= accepted_blocks == paired_blocks == delivered <= accepted * BATCH,
            "delivered and paired blocks disagree")
    first50, first95, last50, last95 = integer_fields(row, "first_p50_ns first_p95_ns last_p50_ns last_p95_ns")
    require(first50 <= first95 <= last95 and first50 <= last50 <= last95, "refill percentile ordering is invalid")
    in_tail, first_tail, last_tail, end = integer_fields(row, "tail_published_blocks first_in_tail last_in_tail tail_last_publish_ns")
    require(first_tail <= last_tail <= paired and last_tail <= in_tail <= min(last_tail * BATCH, paired_blocks)
            and (end > 0) == (in_tail > 0), "tail completion counts disagree")


def median(values):
    seen = sorted(values)
    if not seen:
        return None
    return Fraction(seen[(len(seen) - 1) // 2] + seen[len(seen) // 2], 2)


def calculations(blocks):
    samples = defaultdict(list)
    for (platform, kind, voices, number), group in blocks.items():
        require(set(group) == set(PINS), f"incomplete matched block {platform}, {kind}, {voices}, {number}")
        for metric in METRICS[kind]:
            for effect, (origin, candidate) in EFFECTS.items():
                base, updated = group[origin], group[candidate]
                direction = "candidate_first" if int(updated["position"]) < int(base["position"]) else "candidate_second"
                pair = (int(base[metric]), int(updated[metric]))
                for stratum in ("ALL", direction):
                    samples[platform, kind, str(voices), metric, effect, stratum].append(pair)
    result = {}
    for labels, pairs in samples.items():
        require(len(pairs) == (12 if labels[-1] == "ALL" else 6), f"unbalanced pair count for {labels}")
        differences = [candidate - origin for origin, candidate in pairs]
        percentages = [Fraction(100 * (candidate - origin), origin) for origin, candidate in pairs if origin > 0]
        result[labels] = dict(
            blocks=len(pairs), blocks_with_delta=len(differences),
            from_median=median(origin for origin, _ in pairs), to_median=median(candidate for _, candidate in pairs),
            delta_median=median(differences), delta_min=min(differences), delta_max=max(differences),
            lower=sum(difference < 0 for difference in differences), equal=differences.count(0),
            higher=sum(difference > 0 for difference in differences), ratio_blocks=len(percentages),
            paired_pct_median=median(percentages),
        )
    return result


def compare(path, expected):
    found = set()
    metrics = {metric for fields in METRICS.values() for metric in fields}
    for n, row in enumerate(load(path), 2):
        if row["effect"] not in EFFECTS or row["metric"] not in metrics:
            continue
        key = tuple(row[name] for name in ("platform", "kind", "voices", "metric", "effect", "stratum"))
        require(key in expected and key not in found, f"unexpected or duplicate summary at line {n} for {key}")
        ring, ticks = GEOMETRY[int(row["voices"])]
        require(row["unit"] == "ns" and integer_fields(row, "ring ticks") == (ring, ticks), f"summary units or geometry at line {n}")
        for column, value in expected[key].items():
            observed = None if row[column] == "NA" else Fraction(row[column])
            if column == "paired_pct_median" and observed is not None and value is not None:
                # Publication uses nine decimal places and floating point percentages.
                match = abs(observed - value) <= Fraction(1, 10**8)
            else:
                match = observed == value
            require(match, f"{path.name}:{n} {key} {column} expected {value}, got {row[column]}")
        found.add(key)
    require(found == expected.keys(), f"missing {len(expected) - len(found)} relevant comparison summaries")


def check(folder):
    rows, plan = load(folder / "factor.tsv"), list(schedule())
    require(len(rows) == len(plan), f"expected {len(plan)} capture rows, got {len(rows)}")
    blocks = defaultdict(dict)
    for n, (row, expected) in enumerate(zip(rows, plan), 2):
        try:
            check_run(row, expected)
        except (ValueError, KeyError, ZeroDivisionError) as error:
            raise ValueError(f"factor.tsv:{n} {error}") from error
        platform, kind, voices, number, _, _, variant = expected
        blocks[platform, kind, voices, number][variant] = row
    estimates = calculations(blocks)
    compare(folder / "analysis" / "contrasts.tsv", estimates)
    print(f"{folder.name} verified {len(rows)} runs, {len(blocks)} four-way blocks, "
          f"{sum(row['blocks'] for key, row in estimates.items() if key[-1] == 'ALL')} direct block comparisons "
          f"and {len(estimates)} aggregate rows")
    print(f"  Stereo PCM per ring block {FRAMES_PER_BLOCK} frames or {CHANNELS * FRAMES_PER_BLOCK} interleaved i16 samples. "
          f"Four-block request {BATCH * FRAMES_PER_BLOCK} frames. Nominal period {float(PERIOD) / 10**6:.6f} ms")
    demand, delivered, missing = (sum(int(row[name]) for row in rows) for name in ("demand", "delivered", "missing"))
    shortage_runs = sum(int(row["missing"]) != 0 for row in rows)
    paired = sum(int(row["paired_blocks"]) for row in rows if row["kind"] == "refill")
    tails = sum(int(row["tail_published_blocks"]) for row in rows if row["kind"] == "refill")
    print(f"  Blocks demanded {demand:,}, delivered {delivered:,}, missing {missing:,} in {shortage_runs} runs. "
          f"Refill paired {paired:,}, including {tails:,} tail publications")
    wine_cpu = [int(row["process_cpu_ns"]) for row in rows if row["platform"] == "wine" and row["kind"] == "plain"]
    print(f"  Wine plain CPU readings outside the 10 ms grid {sum(ns % 10_000_000 != 0 for ns in wine_cpu)}/{len(wine_cpu)}")
    for platform in PLATFORMS:
        for kind, voices in CELLS:
            for metric in METRICS[kind]:
                fields = []
                for effect, arms in EFFECTS.items():
                    data = estimates[platform, kind, str(voices), metric, effect, "ALL"]
                    value = data["paired_pct_median"]
                    pct = f"{float(value):+.2f}%" if value is not None else "NA"
                    fields.append(f"{arms[1]}−{arms[0]} {pct} ({data['lower']}/{data['equal']}/{data['higher']})")
                print(f"  {platform} {voices} {metric}  " + "   ".join(fields))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path, help="directory containing factor.tsv and analysis/contrasts.tsv")
    parser.add_argument("repeat", type=Path, nargs="?", help="optional second capture directory")
    args = parser.parse_args()
    print("Paired percent medians with counts for lower/equal/higher blocks")
    for folder in (args.first, args.repeat):
        if folder is not None:
            try:
                check(folder)
            except (OSError, ValueError, KeyError, ZeroDivisionError, csv.Error) as error:
                parser.exit(1, f"{folder} {error}\n")


if __name__ == "__main__":
    main()
