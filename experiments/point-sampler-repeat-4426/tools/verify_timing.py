#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Independently summarize a completed wide timestamp capture."""

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from itertools import groupby, product
from pathlib import Path
import re
from statistics import median
import struct


ROOT = Path(__file__).resolve().parent.parent
DEVICES = ("radeon", "nvidia")
ADAPTERS = {"radeon": ("1002:13c0", 64), "nvidia": ("10de:2d59", 32)}
LAYOUTS = ((80, 48), (96, 56))
CELLS = {(w, h, t, g) for (w, h), t, g in product(LAYOUTS, (1, 4), (4096, 16384))}
KEYS = set(product((0, 1), range(64)))
CELL_FIELDS = ("width", "height", "taps", "groups")


@dataclass(frozen=True)
class Row:
    order: str
    hz: int
    a: int
    b: int

    @property
    def delta(self):
        return Fraction(100 * (self.b - self.a), self.a)


def ordered_quantile(values, fraction):
    ordered = sorted(values)
    position = fraction * (len(ordered) - 1)
    i = int(position)
    remainder = position - i
    return ordered[i] if not remainder else ordered[i] + remainder * (ordered[i + 1] - ordered[i])


def read_capture(path):
    cells = defaultdict(dict)
    with path.open(newline="") as stream:
        for raw in csv.DictReader(stream, delimiter="\t"):
            cell = tuple(int(raw[name]) for name in CELL_FIELDS)
            stage, pair = int(raw["pass"]), int(raw["pair"])
            row = Row(raw["order"], *map(int, (raw["hz"], raw["signed_ticks"], raw["hybrid_ticks"])))
            assert (stage, pair) not in cells[cell], (path.name, cell, stage, pair)
            assert row.order == ("BA" if (stage + pair) & 1 else "AB")
            assert min(row.hz, row.a, row.b) > 0
            cells[cell][stage, pair] = row
    assert set(cells) == CELLS
    for entries in cells.values():
        assert set(entries) == KEYS
        assert len({row.hz for row in entries.values()}) == 1
        for stage in (0, 1):
            assert Counter(entries[stage, pair].order for pair in range(64)) == {"AB": 32, "BA": 32}
    return cells


def cell_stats(entries):
    first = next(iter(entries.values()))
    deltas = {key: row.delta for key, row in entries.items()}
    block = [median(deltas[stage, j] for j in range(i, i + 8)) for stage, i in product(range(2), range(0, 64, 8))]
    balanced = []
    for stage, i in product(range(2), range(0, 64, 2)):
        a, b = entries[stage, i], entries[stage, i + 1]
        assert a.order != b.order
        ratio = Fraction(a.b * b.b, a.a * b.a)
        balanced.append(100 * (float(ratio) ** 0.5 - 1))
    scale = Fraction(10**6, first.hz)
    return {
        "hz": first.hz, "pairs": len(entries),
        "signed_median_us": median(row.a for row in entries.values()) * scale,
        "hybrid_median_us": median(row.b for row in entries.values()) * scale,
        "paired_percent": median(deltas.values()),
        "q1_percent": ordered_quantile(deltas.values(), Fraction(1, 4)),
        "q3_percent": ordered_quantile(deltas.values(), Fraction(3, 4)),
        "ab_percent": median(d for key, d in deltas.items() if entries[key].order == "AB"),
        "ba_percent": median(d for key, d in deltas.items() if entries[key].order == "BA"),
        "pass0_percent": median(deltas[0, i] for i in range(64)),
        "pass1_percent": median(deltas[1, i] for i in range(64)),
        "adjacent_balanced_percent": median(balanced),
        "eight_pair_block_low_pct": min(block), "eight_pair_block_high_pct": max(block),
    }


def decimal(value):
    return f"{float(value):.4f}"


def verify_stored(path, stats):
    mismatches = []
    with path.open(newline="") as stream:
        stored = list(csv.DictReader(stream, delimiter="\t"))
    assert len(stored) == len(stats)
    seen = set()
    for row in stored:
        identity = (row["capture"], *(int(row[name]) for name in CELL_FIELDS))
        assert identity not in seen and identity in stats
        seen.add(identity)
        expected = stats[identity]
        assert int(row["threads"]) == identity[-1] * 64
        assert int(row["hz"]) == expected["hz"] and int(row["pairs"]) == expected["pairs"]
        for field in ("signed_median_us", "hybrid_median_us", "paired_percent", "q1_percent", "q3_percent", "ab_percent", "ba_percent", "pass0_percent", "pass1_percent"):
            tolerance = 0.000501 if field.endswith("_us") else 0.005001
            if abs(float(row[field]) - float(expected[field])) > tolerance:
                mismatches.append([*identity, field, row[field], decimal(expected[field])])
    return mismatches


def table(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def valid_sha(value):
    return re.fullmatch(r"[0-9a-f]{64}", value) is not None


@lru_cache
def expected_digest(taps, groups):
    corners = (0,) if taps == 1 else (0, 1)
    tile = [struct.unpack("<I", struct.pack("<f", 1 + (1 << 20) + (y + offset) * 256 + x + offset))[0]
            for y, x, offset in product(range(1, 33), range(1, 65), corners)]
    state = 0xcbf29ce484222325
    for _ in range(groups // 32):
        for word in tile:
            state = ((state ^ word) * 0x100000001b3) & 0xffffffffffffffff
    return f"{state:016x}"


def readback_metadata(evidence, pairs):
    phases = {"check": (0,), "time": (0, 1)}
    adapter_keys = set(product(pairs, DEVICES, phases))
    rows = table(evidence / "timing-adapters.tsv")
    assert len(rows) == len(adapter_keys)
    assert {(r["pair"], r["adapter"], r["phase"]) for r in rows} == adapter_keys
    for row in rows:
        pci, wave = ADAPTERS[row["adapter"]]
        assert row["pci_id"] == pci and int(row["guest_wave"]) == wave
        assert int(row["available_wave_min"]) <= wave <= int(row["available_wave_max"])
        assert int(row["flags"], 16) & 2 == 0

    expected = {(pair, device, phase, stage, *shape) for pair, device, phase in adapter_keys
                for stage in phases[phase] for shape in CELLS}
    rows = table(evidence / "timing-readbacks.tsv")
    assert len(rows) == len(expected)
    seen = set()
    for row in rows:
        shape = tuple(int(row[key]) for key in CELL_FIELDS)
        identity = (row["pair"], row["adapter"], row["phase"], int(row["pass"]), *shape)
        assert identity in expected and identity not in seen
        seen.add(identity)
        _, _, taps, groups = shape
        assert int(row["words_per_variant"]) == groups * 64 * (1 if taps == 1 else 2)
        assert row["hash"] == expected_digest(taps, groups), (identity, row["hash"])
    assert seen == expected
    return len(rows)


def binary_metadata(evidence, pairs):
    roles = {pair: {"A": pair.split("-")[0], "B": pair.split("-")[1]} for pair in pairs}
    matrix = set(product(pairs, DEVICES, ("A", "B"), (1, 4)))
    rows = table(evidence / "timing-containers.tsv")
    assert len(rows) == len(matrix)
    assert {(r["pair"], r["adapter"], r["side"], int(r["taps"])) for r in rows} == matrix
    bindings = defaultdict(set)
    fingerprints = defaultdict(set)
    for row in rows:
        pair, device, side = (row[key] for key in ("pair", "adapter", "side"))
        role = roles[pair][side]
        taps = int(row["taps"])
        assert row["variant"] == role and int(row["bytes"]) > 0
        assert row["dxv"] == "passed" and row["packed_raw_store_mask"] == "12"
        assert valid_sha(row["dxil_sha256"]) and valid_sha(row["bindings_sha256"])
        assert int(row["sample_calls"]) == taps
        imul = 0 if role in ("biased", "signed", "high", "narrow") else (2 if taps == 1 else 4)
        fields = imul if role in ("insert", "recip") else 0
        assert int(row["imul_calls"]) == int(row["high_extracts"]) == imul
        assert int(row["bfi_calls"]) == int(row["ubfe_calls"]) == fields
        fingerprints[role, device, taps].add(row["dxil_sha256"])
        bindings[pair, device, taps].add(row["bindings_sha256"])
    assert all(len(found) == 1 for found in bindings.values())
    assert all(len(found) == 1 for found in fingerprints.values())

    exes = table(evidence / "timing-executables.tsv")
    expected_exes = {(pair, role) for pair in pairs for role in (*roles[pair].values(), "wide")}
    assert len(exes) == len(expected_exes)
    assert {(row["pair"], row["role"]) for row in exes} == expected_exes
    repeated = defaultdict(set)
    for row in exes:
        assert valid_sha(row["recorded_sha256"])
        repeated[row["role"]].add(row["recorded_sha256"])
    assert all(len(found) == 1 for found in repeated.values())
    return len(rows), len(fingerprints)


def regime_rows(pair, cell, entries):
    # 40 microseconds falls between the two recorded A bands in the short biased cases.
    for stage in range(2):
        rows = [entries[stage, i] for i in range(64)]
        band = lambda row: "low" if 10**6 * row.a < 40 * row.hz else "high"
        longest = max(len(list(group)) for _, group in groupby(map(band, rows)))
        for order in ("AB", "BA"):
            chosen = [row for row in rows if row.order == order]
            low = [Fraction(row.a * 10**6, row.hz) for row in chosen if band(row) == "low"]
            high = [Fraction(row.a * 10**6, row.hz) for row in chosen if band(row) == "high"]
            limits = lambda values: (decimal(min(values)), decimal(max(values))) if values else ("", "")
            yield [pair, *cell, stage, order, len(low), len(high), *limits(low), *limits(high), longest]


def write_tsv(path, header, rows):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, help="directory with the exported numeric captures and metadata")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    pairs = (ROOT / "pairs.txt").read_text().split()
    assert len(pairs) == len(set(pairs)) == 14
    assert all(re.fullmatch(r"[a-z0-9]+-[a-z0-9]+", pair) for pair in pairs)
    args.output.mkdir(parents=True, exist_ok=True)

    readbacks = readback_metadata(args.evidence, pairs)
    containers, keys = binary_metadata(args.evidence, pairs)
    stats = {}
    frequencies = defaultdict(set)
    mismatches = []
    regimes = []
    repeated = defaultdict(list)
    for pair in pairs:
        a, b = pair.split("-")
        per_pair = {}
        for device in DEVICES:
            folder = args.evidence / "timing" / pair
            cells = read_capture(folder / f"{device}.tsv")
            for cell, entries in sorted(cells.items()):
                local = cell_stats(entries)
                frequencies[device].add(local["hz"])
                stats[pair, device, *cell] = local
                per_pair[device, *cell] = local
                for name, field in ((a, "signed_median_us"), (b, "hybrid_median_us")):
                    repeated[device, *cell, name].append(local[field])
                if a == "biased" and device == "radeon" and cell[2:] == (1, 4096):
                    regimes.extend(regime_rows(pair, cell, entries))
        mismatches.extend([pair, *row] for row in verify_stored(args.evidence / "timing" / pair / "summary.tsv", per_pair))

    fields = tuple(next(iter(stats.values())))
    write_tsv(args.output / "cells.tsv", ("pair", "device", *CELL_FIELDS, *fields), (
        (*key, *(row[field] if field in ("hz", "pairs") else decimal(row[field]) for field in fields))
        for key, row in stats.items()
    ))
    layouts = []
    for pair, device, w, _, taps, groups in stats:
        if w == 80:
            x = stats[pair, device, 80, 48, taps, groups]["paired_percent"]
            y = stats[pair, device, 96, 56, taps, groups]["paired_percent"]
            layouts.append((pair, device, taps, groups, x, y))
    write_tsv(args.output / "layouts.tsv", ("pair", "device", "taps", "groups", "delta_80x48_pct", "delta_96x56_pct", "shift_pp"), (
        (pair, device, taps, groups, decimal(x), decimal(y), decimal(y-x)) for pair, device, taps, groups, x, y in layouts
    ))
    write_tsv(args.output / "short-biased-regimes.tsv", (
        "pair", *CELL_FIELDS, "pass", "order", "low_count", "high_count", "low_min_us", "low_max_us", "high_min_us", "high_max_us", "longest_pass_streak",
    ), regimes)
    write_tsv(args.output / "repeated-variants.tsv", (
        "device", *CELL_FIELDS, "variant", "capture_medians", "low_us", "high_us", "spread_pct_of_low",
    ), (
        (*key, len(values), decimal(min(values)), decimal(max(values)), decimal(100 * (max(values)/min(values)-1)))
        for key, values in sorted(repeated.items()) if len(values) > 1
    ))
    write_tsv(args.output / "summary-disagreements.tsv", ("pair", "device", *CELL_FIELDS, "field", "stored", "recomputed"), mismatches)

    dispatch_pairs = sum(row["pairs"] for row in stats.values())
    flips = lambda x, y: int(x * y < 0)
    pair_orders = []
    for pair in pairs:
        rows = [(identity[-1], row) for identity, row in stats.items() if identity[0] == pair]
        gaps = [(groups, abs(row["ab_percent"] - row["ba_percent"])) for groups, row in rows]
        pair_orders.append((
            pair, len(rows), sum(flips(row["ab_percent"], row["ba_percent"]) for _, row in rows),
            decimal(max(gap for groups, gap in gaps if groups == 4096)),
            decimal(max(gap for groups, gap in gaps if groups == 16384)),
            decimal(max(abs(row["paired_percent"] - row["adjacent_balanced_percent"]) for _, row in rows)),
        ))
    write_tsv(args.output / "order-by-pair.tsv", (
        "pair", "cells", "ab_ba_sign_reversals", "max_ab_ba_gap_4096_pp", "max_ab_ba_gap_16384_pp", "max_adjacent_balance_shift_pp",
    ), pair_orders)
    write_tsv(args.output / "campaign.tsv", ("metric", "value"), [
        ("variant_pairs", len(pairs)), ("device_captures", 2 * len(pairs)), ("workload_cells", len(stats)),
        ("dispatch_pairs", dispatch_pairs), ("timestamp_observations", 2 * dispatch_pairs),
        ("passes_per_cell", 2), ("pairs_per_pass", 64), ("ab_per_pass", 32), ("ba_per_pass", 32),
        ("order_sign_reversals", sum(flips(row["ab_percent"], row["ba_percent"]) for row in stats.values())),
        ("pass_sign_reversals", sum(flips(row["pass0_percent"], row["pass1_percent"]) for row in stats.values())),
        ("layout_sign_reversals", sum(flips(x, y) for *_, x, y in layouts)),
        ("stored_summary_disagreements", len(mismatches)),
        ("readback_digest_checks", readbacks),
        ("timing_container_records", containers),
        ("variant_adapter_tap_keys", keys),
        *((f"{device}_adapter_and_guest_wave", f"{pci}/wave{wave}") for device, (pci, wave) in ADAPTERS.items()),
        *((f"{device}_timestamp_hz", ",".join(map(str, sorted(frequencies[device])))) for device in DEVICES),
    ])
    print(f"{len(stats)} cells, {dispatch_pairs} timing pairs, {len(mismatches)} summary disagreements, "
          f"{readbacks} expected readback digests, {containers} DXV records")
    return int(bool(mismatches))


if __name__ == "__main__":
    raise SystemExit(main())
