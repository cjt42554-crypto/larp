#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Select identical non-subnormal operand bits for every mode and backend."""

import argparse
import csv
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
GUEST = ROOT / "med3-guest-reference"
ORIGINS = HERE / "origins"
ENDPOINTS = ("zero-first", "zero-last")
SHAPES = ("dynamic", *ENDPOINTS)
DENORM32_OFF = "ba800901 00000000 bf800007"


def rows(path):
    with path.open() as stream:
        yield from csv.DictReader(stream, delimiter="\t")


def is_subnormal(bits):
    return 0 < (int(bits, 16) & 0x7fff_ffff) < 0x0080_0000


def origin(name, original):
    return ORIGINS / name if ORIGINS.is_dir() else original


def direct_corpus():
    expected = {}
    names = {}
    for row in rows(origin("hip-explicit.tsv", GUEST / "hip-explicit.tsv")):
        wave, ieee, clamp, denorm = (int(row[k]) for k in (
            "wave", "requested_ieee", "requested_dx10", "requested_denorm"))
        assert clamp == denorm == 0 and int(row["mode"], 16) == (0xc0 | ieee << 9)
        triple = tuple(row[k] for k in "abc")
        if any(is_subnormal(x) for x in triple):
            continue
        names[triple] = row["case"]
        expected[wave, ieee, triple] = row["med3"]

    for row in rows(origin("hip-runtime-mode.tsv", ROOT / "med3-dispatch-4612/readback.tsv")):
        wave, ieee = int(row["wave"]), int(row["requested"])
        assert int(row["mode_before_med3"], 16) == (0xc0 | ieee << 9)
        triple = tuple(row[k] for k in "abc")
        neighbor = triple[1] if row["nan_position"] == "0" else triple[0]
        names.setdefault(triple, f"sgpr-snan-{row['sign']}-{row['nan_position']}-{neighbor}")
        assert expected.setdefault((wave, ieee, triple), row["result"]) == row["result"]

    assert len(names) == len(set(names.values()))
    return {name: triple for triple, name in names.items()}, expected


def constant_corpus():
    examples = {shape: {} for shape in ENDPOINTS}
    path = origin("hip-constant-bounds.tsv", GUEST / "candidate/native/results/constant-bounds.tsv")
    for row in rows(path):
        shape, label = row["case"].split(".", 1)
        if shape not in examples:
            continue
        values = tuple(row[k] for k in "abc")
        if not any(is_subnormal(bits) for bits in values):
            examples[shape][label] = values
    return examples


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--out", type=Path, default=HERE / "inputs")
    opts = args.parse_args()
    opts.out.mkdir(parents=True, exist_ok=True)
    dynamic, reference = direct_corpus()
    endpoints = constant_corpus()
    with (opts.out / "vectors.tsv").open("w", newline="") as raw, \
         (opts.out / "native-dynamic.tsv").open("w", newline="") as native, \
         (opts.out / "endpoint-inputs.tsv").open("w", newline="") as constants:
        a, b, c = [csv.writer(f, delimiter="\t", lineterminator="\n") for f in (raw, native, constants)]
        a.writerow(("shape", "case", "a", "b", "c"))
        b.writerow(("wave", "ieee", "mode", "shape", "case", "a", "b", "c", "result"))
        c.writerow(("shape", "case", "a", "b", "c"))
        for name, bits in dynamic.items():
            a.writerow(("dynamic", name, *bits))
            for wave in (32, 64):
                for ieee in (0, 1):
                    b.writerow((wave, ieee, f"{0xc0 | ieee << 9:08x}", "dynamic", name, *bits,
                                reference[wave, ieee, bits]))
        for shape, inputs in endpoints.items():
            for name, bits in inputs.items():
                a.writerow((shape, name, bits[0 if shape == "zero-first" else 2], "00000000", "00000000"))
                c.writerow((shape, name, *bits))

    path = origin("programs-before-fixed-denorm.tsv", GUEST / "candidate/inputs/programs.tsv")
    source = {r["shape"]: r for r in rows(path)}
    with (opts.out / "programs.tsv").open("w", newline="") as file:
        out = csv.writer(file, delimiter="\t", lineterminator="\n")
        out.writerow(("shape", "words", "assembly"))
        for shape in SHAPES:
            out.writerow((shape, f"{DENORM32_OFF} {source[shape]['words']}",
                          f"s_setreg_imm32_b32 hwreg(HW_REG_MODE, 4, 2), 0 | s_nop 7 | {source[shape]['assembly']}"))
    print(f"{len(dynamic)} direct triples and {sum(map(len, endpoints.values()))} literal-bound endpoints")


if __name__ == "__main__":
    main()
