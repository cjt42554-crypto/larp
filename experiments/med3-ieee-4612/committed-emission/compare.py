#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Match committed MED3 DXIL to all frozen candidate signatures."""

import argparse
import csv
from hashlib import sha256
from itertools import product
from pathlib import Path
import subprocess
import sys


ADAPTERS = (("amd", "0"), ("nv", "0"), ("nv", "4"))
WAVES = ("32", "64")
MODES = ("off", "on", "untouched")


def read_tsv(path):
    with path.open(newline="", encoding="utf-8") as data:
        return list(csv.DictReader(data, delimiter="\t"))


def signatures(path):
    rows = read_tsv(path)
    result = {}
    for row in rows:
        key = tuple(row[column] for column in ("device", "mask", "guest_wave", "shape", "mode"))
        assert key not in result, key
        assert row["candidate_dxv"] == "pass", key
        result[key] = (int(row["candidate_bytes"]), row["candidate_sha256"])
    return result


def compare(args):
    shapes = tuple(row["shape"] for row in read_tsv(args.emissions / "programs.tsv"))
    assert len(shapes) == len(set(shapes)) == 13
    reference = signatures(args.reference_signatures)
    assert set(reference) == {
        (adapter, mask, wave, shape, mode)
        for (adapter, mask), wave, shape, mode in product(ADAPTERS, WAVES, shapes, MODES)
    }
    rows = []
    for (adapter, mask), wave in product(ADAPTERS, WAVES):
        group = f"{adapter}-{mask}-{wave}"
        emitted = args.emissions / f"{group}-emit"
        expected_names = {f"{shape}-{mode}-guest{wave}.dxil" for shape, mode in product(shapes, MODES)}
        assert {path.name for path in emitted.glob("*.dxil")} == expected_names, emitted
        if args.frozen:
            suffix = "physical" if wave == "32" else "emit"
            frozen = args.frozen / f"{group}-{suffix}"
            assert {path.name for path in frozen.glob("*.dxil")} == expected_names, frozen
        for shape, mode in product(shapes, MODES):
            key = (adapter, mask, wave, shape, mode)
            file = emitted / f"{shape}-{mode}-guest{wave}.dxil"
            data = file.read_bytes()
            expected_bytes, expected_hash = reference[key]
            digest = sha256(data).hexdigest()
            assert (len(data), digest) == (expected_bytes, expected_hash), key
            if args.frozen:
                assert data == (frozen / file.name).read_bytes(), key
            if args.dxv:
                validator = subprocess.run([args.dxv, file], capture_output=True, text=True)
                assert validator.returncode == 0, (key, validator.stdout, validator.stderr)
            rows.append((*key, len(data), digest, expected_bytes, expected_hash,
                         "yes" if args.frozen else "unchecked", "pass" if args.dxv else "unchecked"))
    assert len(rows) == 234
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("emissions", type=Path)
    parser.add_argument("reference_signatures", type=Path)
    parser.add_argument("--frozen", type=Path, help="original wave32 physical and wave64 emit directories")
    parser.add_argument("--dxv", help="optional DXV executable")
    args = parser.parse_args()
    rows = compare(args)
    result = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    result.writerow(("device", "mask", "guest_wave", "shape", "mode", "commit_bytes", "commit_sha256",
                     "frozen_bytes", "frozen_sha256", "byte_compare", "dxv"))
    result.writerows(rows)
    distinct = len({row[6] for row in rows})
    print(f"{len(rows)} matching signatures, {distinct} distinct DXIL SHA-256", file=sys.stderr)


if __name__ == "__main__":
    main()
