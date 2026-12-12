#!/usr/bin/env python3
"""Verify the saved XMA timing matrix without building or running its benchmark."""

from argparse import ArgumentParser
from collections import Counter
import csv
from dataclasses import dataclass
from hashlib import sha256
from itertools import combinations, product
from math import ceil, floor, isclose, isfinite, sqrt
from pathlib import Path
import re
import sys


ARMS = ("145c1169", "06e452d9", "buffered", "f21a0d60", "4649-preserve-pcm")
DATA_SETS = (11, 29)
PAIRS = (
    (ARMS[0], ARMS[1]), (ARMS[1], ARMS[2]), (ARMS[3], ARMS[4]),
    (ARMS[1], ARMS[4]), (ARMS[2], ARMS[4]), (ARMS[0], ARMS[4]),
)
METRICS = ("cpu_per_frame", "wall_per_frame", "wall95", "cpu95")
RINGS = (2, 31)
BLOCKS = 20
ROUNDS = 6
SAMPLES_PER_FRAME = 512
SAMPLES_PER_BLOCK = 128
TIMING_FIELDS = (
    "block", "position", "arm", "case", "cpu", "voices", "frames", "blocks", "rings", "rounds",
    "ticks", "wall_ns", "cpu_ns", "wall50", "wall95", "cpu50", "cpu95", "clock_wall50",
    "clock_wall95", "clock_cpu50", "clock_cpu95",
)
PCM_FIELDS = (
    "case", "rings", "arm", "voice", "words", "different_from_main", "max_lsb",
    "rms_lsb", "nonzero_words", "sha256",
)
DELTA_FIELDS = (
    "case", "rings", "reference", "candidate", "metric", "pairs", "reference_ns",
    "candidate_ns", "median_pct", "q1_pct", "q3_pct", "ab_pct", "ba_pct", "lower_pairs",
)
SOURCE_FILES = (
    "build.sh", "compare.py", "mono-fixture.py", "mono-signal.rs", "split-source.py", "voicebench.rs",
)
FIXTURES = {"active-mono": 9818, "stereo-midpoint": 546,
            "stereo-frame-valid": 546, "stereo-inverted-valid": 546}


@dataclass(frozen=True)
class Scenario:
    channels: int
    voices: int
    packets: int
    density: int
    loops: int = 0
    audible: bool = True

    @property
    def frames_per_voice(self):
        return self.packets * self.density + self.loops * 7

    @property
    def frames(self):
        return self.voices * self.frames_per_voice

    @property
    def blocks_per_voice(self):
        trim = SAMPLES_PER_BLOCK * (2 * self.loops + 1) if self.loops else 0
        samples = self.frames_per_voice * SAMPLES_PER_FRAME - trim + SAMPLES_PER_FRAME // 2
        return ceil(samples * self.channels / SAMPLES_PER_BLOCK)

    @property
    def blocks(self):
        return self.voices * self.blocks_per_voice

    def ticks(self, rings):
        return ceil(self.blocks_per_voice / rings)


CASES = {
    "mono6": Scenario(1, 1, 384, 6, audible=False),
    "mono60": Scenario(1, 1, 40, 60, audible=False),
    "stereo6": Scenario(2, 1, 384, 6),
    "stereo29": Scenario(2, 1, 80, 29),
    "stereo-loop": Scenario(2, 1, 192, 12, loops=4),
    "stereo-8": Scenario(2, 8, 24, 12),
    "mono-live": Scenario(1, 1, 640, 1),
    "mono-live-8": Scenario(1, 8, 80, 1),
    "stereo-midpoint": Scenario(2, 1, 384, 6),
}
SHAPES = tuple(product(CASES, RINGS))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def integer(row, key):
    value = row[key]
    if not re.fullmatch(r"[0-9]+", value):
        raise ValueError(f"invalid unsigned integer for {key}")
    return int(value)


def decimal(row, key):
    value = float(row[key])
    require(isfinite(value), f"invalid finite number for {key}")
    return value


def close(value, expected, places=3):
    return isclose(value, expected, rel_tol=0, abs_tol=0.500001 * 10 ** -places)


def read_table(path, fields):
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        require(tuple(reader.fieldnames or ()) == fields, f"{path.name}: columns changed")
        for row in reader:
            require(None not in row and None not in row.values(), f"{path.name}: incomplete record")
            yield row


def file_hash(path):
    h = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def source_receipt(root):
    result = []
    for name in SOURCE_FILES:
        path = root / name
        require(path.stat().st_size > 0, f"empty source file {name}")
        result.append((name, file_hash(path)))
    for fixture, bits in FIXTURES.items():
        path = root / f"{fixture}.hex"
        encoded = bytes.fromhex(path.read_text())
        require(len(encoded) == ceil(bits / 8), f"{fixture}: unexpected fixture length")
        require(int.from_bytes(encoded[:2], "big") >> 1 == bits,
                f"{fixture}: wrong encoded bit count")
        result.append((path.name, file_hash(path)))
    for cpu in DATA_SETS:
        for name in ("times.tsv", "deltas.tsv", "pcm.tsv"):
            path = root / f"core-{cpu}" / name
            result.append((path.relative_to(root).as_posix(), file_hash(path)))
    return result


def ordinal_for(rank, count):
    return (rank * count + 99) // 100


def check_timing_semantics(row):
    fields = [name for name in TIMING_FIELDS if name not in {"arm", "case"}]
    t = {f: integer(row, f) for f in fields}
    block, arm, name, rings = t["block"], row["arm"], row["case"], t["rings"]
    sample = CASES[name]
    ticks = sample.ticks(rings) * ROUNDS
    require((t["voices"], t["frames"], t["blocks"], t["ticks"], t["rounds"])
            == (sample.voices, sample.frames, sample.blocks, ticks, ROUNDS),
            f"unexpected work counts at {block}/{name}/{rings}/{arm}")
    # The stored timing system calls surround the wall clock readings. Raw
    # CPU may exceed inner wall, and subtracting a median remains an estimate.
    require(t["cpu_ns"] > t["clock_cpu50"] * ticks and t["wall_ns"] > 0,
            "nonpositive pass time after clock control")
    for metric in ("cpu", "wall"):
        p50, p95 = t[metric + "50"], t[metric + "95"]
        c50, c95 = t["clock_" + metric + "50"], t["clock_" + metric + "95"]
        i50, i95 = ordinal_for(50, ticks), ordinal_for(95, ticks)
        least_total = (i95 - i50) * p50 + (ticks - i95 + 1) * p95
        require(0 < p50 <= p95 and 0 < c50 <= c95 and t[metric + "_ns"] >= least_total,
                f"impossible clock percentiles at {block}/{name}/{rings}/{arm}")
    return t


def load_clock_runs(root, cpu):
    # Verify the input CSV's physical row order as well as its groups. The
    # five arms shift after each AB/BA block pair. The 18 shapes rotate by five.
    bins = {}
    take = iter(read_table(root / f"core-{cpu}" / "times.tsv", TIMING_FIELDS))
    occupancy = Counter()
    shape_positions = Counter()
    precedes = Counter()
    for block in range(BLOCKS):
        start = (block // 2) % len(ARMS)
        order = (*ARMS[start:], *ARMS[:start])
        if block % 2:
            order = order[::-1]
        offset = (5 * block) % len(SHAPES)
        for shape_index, (name, rings) in enumerate((*SHAPES[offset:], *SHAPES[:offset])):
            shape_positions[name, rings, shape_index] += 1
            group = {}
            for position, arm in enumerate(order):
                row = next(take, None)
                require(row is not None, "timing table ended inside a complete block")
                require((row["case"], integer(row, "rings"), integer(row, "block"),
                         row["arm"], integer(row, "position"), integer(row, "cpu"))
                        == (name, rings, block, arm, position, cpu),
                        f"unexpected record order at CPU {cpu}, {block}/{name}/{rings}/{position}")
                group[arm] = check_timing_semantics(row)
                occupancy[name, rings, arm, position] += 1
            for a, b in combinations(order, 2):
                precedes[name, rings, a, b] += 1
            bins[block, name, rings] = group
    require(next(take, None) is None, f"CPU {cpu}: extra timing records")
    require(len(occupancy) == len(SHAPES) * len(ARMS) ** 2 and set(occupancy.values()) == {4},
            "incomplete balance across arm positions")
    require(len(precedes) == len(SHAPES) * len(ARMS) * (len(ARMS) - 1) and set(precedes.values()) == {10},
            "incomplete pair precedence balance")
    require(len(shape_positions) == len(SHAPES) ** 2 and set(shape_positions.values()) == {1, 2},
            "incomplete shape rotation")
    return bins


def load_pcm(root, cpu):
    data = {}
    voice_members = {(name, rings, arm, voice)
                     for name, rings in SHAPES for arm in ARMS
                     for voice in range(CASES[name].voices)}
    for row in read_table(root / f"core-{cpu}" / "pcm.tsv", PCM_FIELDS):
        name, rings, arm, voice = row["case"], integer(row, "rings"), row["arm"], integer(row, "voice")
        key = name, rings, arm, voice
        require(key in voice_members and key not in data, "duplicate or unexpected PCM voice")
        words, different, peak, nonzero = (integer(row, f) for f in
                                            ("words", "different_from_main", "max_lsb", "nonzero_words"))
        require(words == CASES[name].blocks_per_voice * SAMPLES_PER_BLOCK,
                f"wrong PCM output length at {key}")
        require(nonzero <= words and bool(nonzero) == CASES[name].audible,
                f"invalid audible/silent control at {key}")
        fingerprint = row["sha256"]
        require(re.fullmatch(r"[0-9a-f]{64}", fingerprint) is not None, f"invalid SHA-256 at {key}")
        rms = decimal(row, "rms_lsb")
        if different == 0:
            require(peak == 0 and rms == 0, f"nonzero PCM difference at {key}")
        else:
            require(0 < different <= words and 0 < peak <= 65535,
                    f"invalid reported PCM error at {key}")
            lower = sqrt((peak ** 2 + different - 1) / words)
            upper = peak * sqrt(different / words)
            require(lower - 0.5e-7 <= rms <= upper + 0.5e-7, f"PCM RMS inconsistent at {key}")
        data[key] = words, different, peak, rms, nonzero, fingerprint
    require(set(data) == voice_members, "incomplete PCM captures")
    nonidentical = []
    for (name, rings, arm, voice), row in data.items():
        baseline = data[name, rings, ARMS[0], voice]
        require(row == data[name, RINGS[1] if rings == RINGS[0] else RINGS[0], arm, voice],
                f"ring-size dependent output at {name}/{arm}/{voice}")
        require((row[5] == baseline[5]) == (row[1] == 0),
                f"digest and error count disagree at {name}/{rings}/{arm}/{voice}")
        if not CASES[name].audible:
            digest = sha256(bytes(2 * row[0])).hexdigest()
            require(row[5] == digest, f"expected literal zero PCM at {name}/{arm}/{rings}/{voice}")
        if row[1]:
            nonidentical.append((name, rings, arm, voice, *row))
    expected = {(name, rings, ARMS[3], voice)
                for name, rings in SHAPES if name in {"mono-live", "mono-live-8", "stereo-midpoint"}
                for voice in range(CASES[name].voices)}
    require({row[:4] for row in nonidentical} == expected and all(row[5:7] == (1, 1) for row in nonidentical),
            "unexpected PCM difference pattern for the pinned experiment")
    return data


def quantile(samples, p):
    """Inclusive linear interpolation, independent of the collector's quantiles."""
    items = sorted(samples)
    position = (len(items) - 1) * p
    lower, upper = floor(position), ceil(position)
    return items[lower] + (position - lower) * (items[upper] - items[lower])


def median(samples):
    return quantile(samples, 0.5)


def duration(t, metric):
    if metric == "cpu_per_frame":
        return (t["cpu_ns"] - t["ticks"] * t["clock_cpu50"]) / (t["frames"] * t["rounds"])
    if metric in {"cpu_raw_per_frame", "wall_per_frame"}:
        numerator = t["cpu_ns"] if metric == "cpu_raw_per_frame" else t["wall_ns"]
        return numerator / (t["frames"] * t["rounds"])
    return t[metric]


def compute_pair(bins, name, rings, left, right, metric):
    baseline, candidate, forward, reverse, percent, raw_cpu = [], [], [], [], [], []
    for block in range(BLOCKS):
        group = bins[block, name, rings]
        first, second = group[left], group[right]
        a, b = duration(first, metric), duration(second, metric)
        diff = (b / a - 1) * 100
        baseline.append(a)
        candidate.append(b)
        percent.append(diff)
        order = forward if first["position"] < second["position"] else reverse
        order.append(diff)
        if metric == "cpu_per_frame":
            raw_cpu.append((duration(second, "cpu_raw_per_frame") / duration(first, "cpu_raw_per_frame") - 1) * 100)
    require(len(forward) == len(reverse) == BLOCKS // 2, "A/B order count changed")
    return {
        "pairs": len(percent),
        "reference_ns": median(baseline),
        "candidate_ns": median(candidate),
        "median_pct": median(percent),
        "q1_pct": quantile(percent, 0.25),
        "q3_pct": quantile(percent, 0.75),
        "ab_pct": median(forward),
        "ba_pct": median(reverse),
        "lower_pairs": sum(value < 0 for value in percent),
        "first_cycle_pct": median(percent[:BLOCKS // 2]),
        "second_cycle_pct": median(percent[BLOCKS // 2:]),
        "uncorrected_pct": median(raw_cpu) if raw_cpu else None,
    }


def verify_deltas(root, cpu, bins):
    expected = {(name, rings, left, right, metric):
                compute_pair(bins, name, rings, left, right, metric)
                for (name, rings), (left, right), metric in product(SHAPES, PAIRS, METRICS)}
    seen = set()
    for row in read_table(root / f"core-{cpu}" / "deltas.tsv", DELTA_FIELDS):
        key = (row["case"], integer(row, "rings"), row["reference"], row["candidate"], row["metric"])
        require(key in expected and key not in seen, f"unexpected delta key {key}")
        seen.add(key)
        model = expected[key]
        for column in DELTA_FIELDS[5:]:
            if column in {"pairs", "lower_pairs"}:
                correct = integer(row, column) == model[column]
            else:
                correct = close(decimal(row, column), model[column])
            require(correct, f"bad paired statistic for CPU {cpu}, {key}, {column}")
    require(seen == set(expected), "missing paired statistics")
    return expected


def write_table(path, fields, rows):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


def fmt(value):
    return f"{value:.3f}"


def emit_tables(output, source, schedules, summaries, pcm):
    output.mkdir(parents=True, exist_ok=True)
    write_table(output / "inputs.tsv", ("relative_file", "sha256"), source)
    stats = []
    for label, (left, right), metric, audible in product(DATA_SETS, PAIRS, METRICS, (False, True)):
        cells = [v for (name, _, a, b, unit), v in summaries[label].items()
                 if (a, b, unit) == (left, right, metric) and (not audible or CASES[name].audible)]
        medians = [v["median_pct"] for v in cells]
        stats.append((label, "audible" if audible else "all", left, right, metric, len(cells),
                      *(fmt(v) for v in (min(medians), median(medians), max(medians))),
                      sum(v < 0 for v in medians), sum(v["q3_pct"] < 0 for v in cells),
                      sum(v["q1_pct"] > 0 for v in cells)))
    write_table(output / "effect-summary.tsv", (
        "logical_cpu", "scope", "reference", "candidate", "metric", "cells", "min_cell_median_pct",
        "median_cell_median_pct", "max_cell_median_pct", "negative_cell_medians",
        "negative_cell_q3", "positive_cell_q1",
    ), stats)
    sensitivity = []
    for cpu in DATA_SETS:
        for (name, rings, left, right, metric), s in summaries[cpu].items():
            sensitivity.append((cpu, name, rings, left, right, metric, fmt(s["median_pct"]),
                                fmt(s["ab_pct"] - s["ba_pct"]),
                                fmt(s["second_cycle_pct"] - s["first_cycle_pct"]),
                                fmt(s["uncorrected_pct"]) if s["uncorrected_pct"] is not None else "-"))
    write_table(output / "sensitivity.tsv", (
        "logical_cpu", "case", "rings", "reference", "candidate", "metric", "paired_median_pct",
        "ab_minus_ba_pp", "second_cycle_minus_first_pp", "uncorrected_cpu_pct",
    ), sensitivity)
    clock_rows = []
    for cpu, bins in schedules.items():
        all_samples = [arm for group in bins.values() for arm in group.values()]
        cpu_removed = [100 * t["ticks"] * t["clock_cpu50"] / t["cpu_ns"] for t in all_samples]
        clock_rows.append((cpu, len(all_samples), sum(t["ticks"] for t in all_samples),
                           min(t["clock_cpu50"] for t in all_samples), max(t["clock_cpu50"] for t in all_samples),
                           *(fmt(v) for v in (min(cpu_removed), median(cpu_removed), max(cpu_removed)))))
    write_table(output / "clock-control.tsv", (
        "logical_cpu", "processes", "timed_pump_calls", "min_clock_cpu50_ns", "max_clock_cpu50_ns",
        "min_removed_pct", "median_removed_pct", "max_removed_pct",
    ), clock_rows)
    write_table(output / "pcm-summary.tsv", (
        "logical_cpu", "arm", "voice_ring_receipts", "words", "differing_words",
        "largest_reported_lsb_difference", "different_voices",
    ), ((cpu, arm, len(records), sum(r[0] for r in records), sum(r[1] for r in records),
         max(r[2] for r in records), sum(bool(r[1]) for r in records))
        for cpu in DATA_SETS for arm in ARMS
        for records in [[r for key, r in pcm[cpu].items() if key[2] == arm]]))


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("timing", type=Path, help="root containing core-11/, core-29/ and benchmark source")
    parser.add_argument("--out", type=Path, help="directory for audited tables")
    args = parser.parse_args(argv)
    source = source_receipt(args.timing)
    schedules, summaries, pcm = {}, {}, {}
    for cpu in DATA_SETS:
        schedules[cpu] = load_clock_runs(args.timing, cpu)
        pcm[cpu] = load_pcm(args.timing, cpu)
        summaries[cpu] = verify_deltas(args.timing, cpu, schedules[cpu])
        cases = schedules[cpu]
        records = sum(len(group) for group in cases.values())
        ticks = sum(record["ticks"] for group in cases.values() for record in group.values())
        print(f"CPU {cpu} checked {records:,} processes, {ticks:,} pump calls, "
              f"{len(summaries[cpu])} summary rows and {len(pcm[cpu])} PCM receipts")
    require(pcm[11] == pcm[29], "PCM hashes or counts differ between affinities")
    print("All 18 shapes per affinity passed order and work-count checks. PCM receipts match across affinities.")
    if args.out is not None:
        emit_tables(args.out, source, schedules, summaries, pcm)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as error:
        sys.exit(f"verification failed: {error}")
