#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the saved multidimensional first-lane campaign using only its TSVs."""

from collections import Counter
import csv
from functools import lru_cache
from itertools import product
from math import prod
from pathlib import Path
import re


RESULTS = Path(__file__).resolve().parent / "results"
SOURCE = "aad142541251e01b348beb1e5ea20ed6cae6f83e"
ARMS = ("upstream-opt", "numeric-opt", "prototype-debug", "prototype-opt", "bounded-debug", "bounded-opt")
BASELINES = ARMS[:2]
CARDS = (("nvidia", (3232, 6432)), ("radeon", (3232, 3264, 6432, 6464)))
SHAPES = ((8, 8, 1), (16, 8, 1), (4, 8, 4))
SEEDS = (0x13570000, 0xeace0000)
TYPES = ("uniform", "varying")
U32 = (1 << 32) - 1
HEX = re.compile(r"[0-9a-f]+")
BUILD = "arm source lower alike buffer_tests executable"
KEY = "card arm repeat pair shape type"
PROGRAM = KEY + " minimum maximum host_threads bytes sha256"
READ = KEY + " seed threads wrong output_hex"
BYTES = {
    "uniform": (2476, 2476, 2496),
    "baseline": (2488, 2492, 2508),
    "guest32": (2624, 2632, 2692),
    "split64": (2760, 2764, 2832),
    "host64": (2620, 2636, 2700),
}


def equal(got, want, label):
    if got != want:
        raise ValueError(f"{label}: expected {want!r}, got {got!r}")


def hex_text(value, length, label):
    if len(value) != length or not HEX.fullmatch(value):
        raise ValueError(f"{label}: expected {length} lowercase hexadecimal characters")


def table(path, header, count):
    fields = header.split()
    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream, delimiter="\t", strict=True)
        equal(next(rows, None), fields, f"{path.name} header")
        data = list(rows)
    equal(len(data), count, f"{path.name} row count")
    for number, row in enumerate(data, start=2):
        equal(len(row), len(fields), f"{path.name} line {number} column count")
    return data


def check_builds(results):
    rows = table(results / "builds.tsv", BUILD, len(ARMS))
    equal({r[0] for r in rows}, set(ARMS), "build arms")
    stamps = {}
    for arm, source, lower, alike, fixture, exe in rows:
        equal(source, SOURCE, f"{arm} source revision")
        for key, value in zip(("lower", "alike", "buffer_tests", "executable"), (lower, alike, fixture, exe)):
            hex_text(value, 64, f"{arm} {key} SHA-256")
        stamps[arm] = (lower, alike, fixture, exe)
    equal(len({v[2] for v in stamps.values()}), 1, "shared fixture source")
    equal(len({v[3] for v in stamps.values()}), len(ARMS), "distinct runner images")
    for prefix in ("prototype", "bounded"):
        equal(stamps[prefix + "-debug"][:3], stamps[prefix + "-opt"][:3], f"{prefix} debug/opt source")
    equal(len({v[0] for v in stamps.values()}), 4, "distinct lower.rs inputs")
    equal(len({stamps[arm][1] for arm in ARMS[1:]}), 1, "shared patched alike.rs")
    equal(len({v[1] for v in stamps.values()}), 2, "upstream and patched alike.rs inputs")
    return len(stamps)


def work_items():
    # Fixed campaign order from capture.py. All other checks are independent.
    for arm, repeat, (card, pairs) in product(ARMS, (1, 2, 3), CARDS):
        for pair, shape, kind in product(pairs, SHAPES, TYPES):
            yield card, arm, repeat, pair, shape, kind


def dims(shape):
    return "x".join(map(str, shape))


def identity(item):
    card, arm, repeat, pair, shape, kind = item
    return [card, arm, str(repeat), str(pair), dims(shape), kind]


def program_form(item):
    _, arm, _, pair, _, kind = item
    if kind == "uniform":
        return "uniform"
    if arm in BASELINES:
        return "baseline"
    guest, host = divmod(pair, 100)
    if guest == 32:
        return "guest32"
    return "split64" if host == 32 else "host64"


def check_programs(results, items):
    rows = table(results / "programs.tsv", PROGRAM, len(items))
    forms = {}
    for item, row in zip(items, rows):
        key = identity(item)
        label = "program " + " ".join(key)
        equal(row[:6], key, f"{label} identity")
        _, _, _, _, shape, _ = item
        form = program_form(item)
        if form in ("uniform", "baseline"):
            minimum, maximum, host_shape = 0, U32, shape
        else:
            minimum = maximum = 64 if form == "host64" else 32
            host_shape = (prod(shape), 1, 1)
        size = BYTES[form][SHAPES.index(shape)]
        equal(row[6:10], [str(minimum), str(maximum), dims(host_shape), str(size)], f"{label} metadata")
        digest = row[-1]
        hex_text(digest, 64, f"{label} SHA-256")
        # This compares repeats, cards, guest32 host limits and paired builds.
        # Uniform always uses the same three shapes across all build arms.
        equal(digest, forms.setdefault((form, shape), digest), f"{label} matched DXIL SHA-256")
    equal(set(forms), set(product(BYTES, SHAPES)), "DXIL form and shape coverage")
    equal(len(set(forms.values())), 15, "distinct emitted DXIL digests")
    return len(rows), len(set(forms.values()))


def flat_index(point, shape):
    x, y, z = point
    width, height, _ = shape
    return (z * height + y) * width + x


@lru_cache(maxsize=None)
def output_model(shape, wave, seed, varying):
    width, height, depth = shape
    order = [(x, y, z) for z, y, x in product(range(depth), range(height), range(width))]
    equal(len(order) % wave, 0, "complete guest waves")
    linear = [flat_index(point, shape) for point in order]
    equal(linear, list(range(prod(shape))), "unique x-fastest store addresses")
    expected = []
    for start in range(0, len(order), wave):
        first = flat_index(order[start], shape)
        source = seed + (256 * first if varying else 0)
        expected.extend((source + i) & U32 for i in linear[start:start + wave])
    return tuple(expected)


def check_reads(results, items):
    rows = table(results / "reads.tsv", READ, len(items) * len(SEEDS))
    sizes, misses, failing_rows = Counter(), Counter(), Counter()
    for (item, seed), row in zip(product(items, SEEDS), rows):
        card, arm, _, pair, shape, kind = item
        key = identity(item) + [f"{seed:08x}", str(prod(shape))]
        label = "read " + " ".join(key)
        equal(row[:8], key, f"{label} identity")
        words = prod(shape)
        encoded = row[-1]
        hex_text(encoded, 8 * words, f"{label} words")
        actual = tuple(int(encoded[i:i + 8], 16) for i in range(0, len(encoded), 8))
        guest = pair // 100
        varying = kind == "varying"
        oracle = output_model(shape, guest, seed, varying)
        broken = arm in BASELINES and varying and (
            (card == "nvidia" and pair == 6432) or (card == "radeon" and pair in (3232, 3264))
        )
        wrong = tuple(i for i, (value, want) in enumerate(zip(actual, oracle)) if value != want)
        positions = tuple(i for i in range(words) if broken and i % 64 >= 32)
        equal(wrong, positions, f"{label} mismatch indices")
        equal(row[-2], str(len(wrong)), f"{label} recorded mismatch count")
        if broken:
            # The observed baseline outputs follow 32-wide runs on NVIDIA
            # and 64-wide runs on Radeon for these captures.
            observed_wave = 32 if card == "nvidia" else 64
            baseline = output_model(shape, observed_wave, seed, varying)
            for i in positions:
                equal(actual[i], baseline[i], f"{label} baseline word {i}")
        sizes[arm] += words
        misses[arm, card] += len(wrong)
        failing_rows[arm] += bool(wrong)

    for arm in ARMS:
        equal(sizes[arm], 23040, f"{arm} word coverage")
        equal(failing_rows[arm], 54 if arm in BASELINES else 0, f"{arm} failing readbacks")
        for card, _ in CARDS:
            want = {"nvidia": 960, "radeon": 1920}[card] if arm in BASELINES else 0
            equal(misses[arm, card], want, f"{arm} {card} mismatches")
    return len(rows), sizes, misses


def check(results=RESULTS):
    """Validate the fixed campaign in `results` and return its counts."""
    results = Path(results)
    items = tuple(work_items())
    builds = check_builds(results)
    programs, digests = check_programs(results, items)
    reads, words, misses = check_reads(results, items)
    return {
        "builds": builds, "programs": programs, "dxil_digests": digests, "readbacks": reads,
        "words": sum(words.values()), "candidate_words": sum(words[arm] for arm in ARMS[2:]),
        "mismatches": dict(misses),
    }


if __name__ == "__main__":
    result = check()
    print(f"Verified {result['builds']} builds, {result['programs']} program records, "
          f"{result['dxil_digests']} distinct DXIL digests, {result['readbacks']} readbacks and "
          f"{result['words']:,} words.")
    for arm in BASELINES:
        print(f"{arm}: {result['mismatches'][arm, 'nvidia']:,} NVIDIA and "
              f"{result['mismatches'][arm, 'radeon']:,} Radeon mismatches at the expected indices.")
    print(f"The four candidate builds match all {result['candidate_words']:,} reference words.")
