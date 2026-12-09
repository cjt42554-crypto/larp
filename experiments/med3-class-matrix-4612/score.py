#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Score exact non-NaN bits and the NaN class of normal MED3 controls."""

import argparse
from collections import Counter
import csv
import hashlib
from itertools import product
from pathlib import Path
import subprocess

from inputs import ENDPOINTS, HERE, SHAPES, is_subnormal, rows


MODES = ("off", "on")
ADAPTERS = ("amd", "nv")
WAVES = (32, 64)
DIFFERENCES = ("nan_class", "zero_sign", "finite_sign", "infinity_sign", "other_value")
COUNTS = ("matches", *DIFFERENCES, "nan_bits_ignored", "nan_quiet_bit_ignored")


def nan(bits):
    return bits & 0x7fff_ffff > 0x7f80_0000


def discrepancy(expected, observed):
    if expected == observed or (nan(expected) and nan(observed)):
        return "matches"
    if nan(expected) or nan(observed):
        return "nan_class"
    if expected ^ observed == 0x8000_0000:
        magnitude = expected & 0x7fff_ffff
        if magnitude == 0:
            return "zero_sign"
        return "infinity_sign" if magnitude == 0x7f80_0000 else "finite_sign"
    return "other_value"


def write_table(path, header, values):
    with path.open("w", newline="") as out:
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(values)


def native(input_dir):
    values = {}
    for row in rows(input_dir / "native-dynamic.tsv"):
        wave, ieee = int(row["wave"]), int(row["ieee"])
        assert int(row["mode"], 16) == (0xc0 | ieee << 9)
        values[wave, ieee, row["shape"], row["case"]] = int(row["result"], 16)

    for row in rows(input_dir / "native-endpoints.tsv"):
        wave, ieee = int(row["wave"]), int(row["requested_ieee"])
        assert row["requested_denorm"] == row["requested_dx10"] == "0"
        assert int(row["mode"], 16) == (0xc0 | ieee << 9)
        shape, case = row["case"].split(".", 1)
        assert shape in ENDPOINTS and not any(is_subnormal(row[k]) for k in "abc")
        values[wave, ieee, shape, case] = int(row["med3"], 16)
    return values


def translated(path, wave, vectors):
    readback = {}
    for row in rows(path):
        if row["ieee"] not in MODES:
            continue
        shape, case = row["shape"], row["case"]
        ieee = int(row["ieee"] == "on")
        key = (ieee, shape, case)
        assert row["configuration"] == "0" and int(row["guest_wave"]) == wave
        assert key not in readback and vectors[shape, case] == tuple(row[k] for k in "abc")
        readback[key] = int(row["med3"], 16)
    assert set(readback) == {(i, s, c) for i in (0, 1) for s, c in vectors}
    return readback


def score(input_dir, runs, output):
    expected = native(input_dir)
    vectors = {(row["shape"], row["case"]): tuple(row[k] for k in "abc") for row in rows(input_dir / "vectors.tsv")}
    endpoints = {(row["shape"], row["case"]): tuple(row[k] for k in "abc")
                 for row in rows(input_dir / "endpoint-inputs.tsv")}
    assert set(expected) == {(w, i, s, c) for w, i in product(WAVES, (0, 1)) for s, c in vectors}
    counts, issues = [], []
    for device, wave in product(ADAPTERS, WAVES):
        data = [translated(runs / rev / f"{device}-0-{wave}-physical/readback.tsv", wave, vectors)
                for rev in ("base", "final")]
        for mode, cohort in product((0, 1), ("dynamic", "literal-zero-bounds")):
            tallies = {"base": Counter(), "final": Counter()}
            total = 0
            for (shape, case), bits in vectors.items():
                if (cohort == "dynamic") != (shape == "dynamic"):
                    continue
                total += 1
                ref = expected[wave, mode, shape, case]
                old, new = [d[mode, shape, case] for d in data]
                states = [discrepancy(ref, x) for x in (old, new)]
                for tally, value, reason in zip(tallies.values(), (old, new), states, strict=True):
                    tally[reason] += 1
                    tally["nan_bits_ignored"] += reason == "matches" and value != ref
                    tally["nan_quiet_bit_ignored"] += nan(value) and nan(ref) and bool((value ^ ref) & 0x0040_0000)
                if states != ["matches", "matches"]:
                    issues.append((device, wave, mode, shape, case, *endpoints.get((shape, case), bits),
                                   *(f"{x:08x}" for x in (ref, old, new)), *states))
            counts.append((device, wave, mode, cohort, total, *(tallies[r][c] for r in tallies for c in COUNTS)))
    write_table(output / "matrix.tsv", ("device", "guest_wave", "ieee", "shape", "samples",
                *(f"{p}_{c}" for p in ("base", "final") for c in COUNTS)), counts)
    write_table(output / "differences.tsv", ("device", "guest_wave", "ieee", "shape", "case", "a", "b", "c",
                "native", "base", "final", "base_difference", "final_difference"), issues)


def compare_static(runs, output, dxv):
    hashes = []
    for device, wave, shape, mode in product(ADAPTERS, WAVES, SHAPES, (*MODES, "untouched")):
        file = f"{shape}-{mode}-guest{wave}.dxil"
        paths = [runs / rev / f"{device}-0-{wave}-{kind}" / file
                 for rev, kind in (("base", "physical"), ("d2", "emit"), ("final", "physical"))]
        payloads = [p.read_bytes() for p in paths]
        results = [hashlib.sha256(payload).hexdigest() for payload in payloads]
        assert payloads[1] == payloads[2], paths
        if dxv:
            for path in paths:
                check = subprocess.run([dxv, path], text=True, capture_output=True, check=True)
                assert "Validation succeeded" in check.stdout + check.stderr, path
        hashes.append((device, wave, shape, mode, *results, len(payloads[2]),
                       int(payloads[1] == payloads[2]), "pass" if dxv else "unverified"))
    write_table(output / "dxil.tsv", ("device", "guest_wave", "shape", "mode", "base_sha256", "d2_sha256",
                "7eeb_sha256", "candidate_bytes", "d2_7eeb_same_bytes", "dxv_all_three"), hashes)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--inputs", type=Path, default=HERE / "inputs")
    args.add_argument("--runs", type=Path, default=HERE / "runs")
    args.add_argument("--output", type=Path, default=HERE / "results")
    args.add_argument("--dxv", type=Path)
    args.add_argument("--counts-only", action="store_true")
    opts = args.parse_args()
    opts.output.mkdir(parents=True, exist_ok=True)
    score(opts.inputs, opts.runs, opts.output)
    if not opts.counts_only:
        compare_static(opts.runs, opts.output, opts.dxv.resolve() if opts.dxv else None)


if __name__ == "__main__":
    main()
