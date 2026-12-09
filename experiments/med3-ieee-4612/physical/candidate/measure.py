#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare pinned shader results and validate each retained DXIL container."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
from itertools import product
from pathlib import Path
import subprocess

from vectors import shader_specs


HERE = Path(__file__).resolve().parent
CONFIGS = (("amd", 0, 0), ("nv", 0, 3), ("nv", 4, 3))
SHAPES = {name: dict(cases) for name, _, cases in shader_specs()}
MODES = ("off", "on", "untouched")


def tsv(path):
    with path.open(newline="") as stream:
        yield from csv.DictReader(stream, delimiter="\t")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dxil_check(path, dxv):
    completed = subprocess.run([dxv, path], capture_output=True, text=True, check=True)
    assert "Validation succeeded." in completed.stdout + completed.stderr, path
    return digest(path), path.stat().st_size, "pass"


def path_for(run, device, mask, wave):
    kind = "physical" if wave == 32 else "emit"
    return run / f"{device}-{mask}-{wave}-{kind}"


def compare_containers(base, candidate, out, dxv):
    as_rows = []
    for (device, mask, _), wave, shape, mode in product(CONFIGS, (32, 64), SHAPES, MODES):
        paths = [path_for(run, device, mask, wave) / f"{shape}-{mode}-guest{wave}.dxil"
                 for run in (base, candidate)]
        as_rows.append(((device, mask, wave, shape, mode), *paths))
    paths = [p for entry in as_rows for p in entry[1:]]
    with ThreadPoolExecutor(max_workers=8) as pool:
        validated = dict(zip(paths, pool.map(lambda p: dxil_check(p, dxv), paths), strict=True))

    tally = Counter()
    with (out / "containers.tsv").open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(("device", "mask", "guest_wave", "shape", "mode", "base_sha256", "base_bytes", "base_dxv",
                         "candidate_sha256", "candidate_bytes", "candidate_dxv", "same_bytes"))
        for (device, mask, wave, shape, mode), usual, new in as_rows:
            before, after = validated[usual], validated[new]
            same = usual.read_bytes() == new.read_bytes()
            if mode != "on":
                assert same, (usual, new)
            tally["unchanged" if same else "changed"] += 1
            writer.writerow((device, mask, wave, shape, mode, *before, *after, int(same)))
    return len(paths), tally


def read_device(path, mask):
    values = {}
    for row in tsv(path):
        key = (row["shape"], row["ieee"], row["case"])
        shape, _, label = key
        assert key not in values
        assert SHAPES[shape][label] == tuple(int(row[k], 16) for k in "abc")
        assert (int(row["configuration"]), row["guest_wave"]) == (mask, "32")
        values[key] = int(row["med3"], 16)
    assert set(values) == {(shape, mode, label) for shape, inputs in SHAPES.items() for label in inputs for mode in MODES}
    return values


def read_native(native, original):
    values = {}
    for path in [original, *sorted(native.glob("*.tsv"))]:
        for row in tsv(path):
            if row["wave"] != "32" or row["requested_denorm"] not in {"0", "3"}:
                continue
            case = row["case"]
            shape = "dynamic" if path == original else path.stem
            if shape == "constant-bounds":
                shape, case = case.rsplit(".", 1)
            ieee, clamp, denorm = (int(row[k]) for k in ("requested_ieee", "requested_dx10", "requested_denorm"))
            key = (shape, ieee, clamp, denorm, case)
            assert key not in values, key
            values[key] = int(row["med3"], 16)
    return values


def is_nan(value):
    return value & 0x7fff_ffff > 0x7f80_0000


def diff_class(native, observed):
    if native == observed:
        return "exact"
    if is_nan(native) and is_nan(observed):
        return "nan_bits"
    if is_nan(native) or is_nan(observed):
        return "nan_class"
    if (native | observed) & 0x7fff_ffff == 0:
        return "zero_sign"
    return "numeric"


def compare_execution(base, candidate, native, out):
    columns = ("exact", "nan_bits", "nan_class", "zero_sign", "numeric")
    with (out / "readback-summary.tsv").open("w", newline="") as summaries, \
         (out / "ieee-on-mismatches.tsv").open("w", newline="") as disagreements:
        writer = csv.writer(summaries, delimiter="\t", lineterminator="\n")
        mismatches = csv.writer(disagreements, delimiter="\t", lineterminator="\n")
        writer.writerow(("device", "mask", "denorm", "shape", "mode", "old_equal_new", "rows",
                         *(f"base_{k}" for k in columns), *(f"candidate_{k}" for k in columns)))
        mismatches.writerow(("device", "mask", "denorm", "shape", "case", "native", "base", "candidate", "class"))
        for device, mask, denorm in CONFIGS:
            path = path_for(base, device, mask, 32)
            usual = read_device(path / "readback.tsv", mask)
            revised = read_device(path_for(candidate, device, mask, 32) / "readback.tsv", mask)
            for shape, mode in product(SHAPES, MODES):
                counts = (Counter(), Counter())
                equal = 0
                for case in SHAPES[shape]:
                    key = (shape, mode, case)
                    old, new = usual[key], revised[key]
                    equal += old == new
                    if mode == "untouched":
                        continue
                    clamp = int(shape == "abs-neg-omod-clamp")
                    expected = native[shape, int(mode == "on"), clamp, denorm, case]
                    for count, value in zip(counts, (old, new), strict=True):
                        count[diff_class(expected, value)] += 1
                    if mode == "on" and new != expected:
                        mismatches.writerow((device, mask, denorm, shape, case,
                                             f"{expected:08x}", f"{old:08x}", f"{new:08x}", diff_class(expected, new)))
                assert mode == "on" or equal == len(SHAPES[shape]), (device, mask, shape, mode)
                writer.writerow((device, mask, denorm, shape, mode, equal, len(SHAPES[shape]),
                                 *(count[k] for count in counts for k in columns)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=HERE / "runs/base")
    parser.add_argument("--candidate", type=Path, default=HERE / "runs/final")
    parser.add_argument("--native", type=Path, default=HERE / "native/results")
    parser.add_argument("--dynamic-reference", type=Path, default=HERE.parent / "hip.tsv")
    parser.add_argument("--dxv", type=Path, help="validate the rebuilt DXIL containers")
    parser.add_argument("--output", type=Path, default=HERE / "results")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.dxv:
        count, stats = compare_containers(args.base, args.candidate, args.output, args.dxv.resolve())
        print(f"{count} DXV passes, {stats['unchanged']} baseline/candidate pairs identical, {stats['changed']} changed")
    native = read_native(args.native, args.dynamic_reference)
    compare_execution(args.base, args.candidate, native, args.output)


if __name__ == "__main__":
    main()
