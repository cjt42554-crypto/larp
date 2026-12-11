#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check all archived words using the existing independent rational FMA oracle."""

from collections import defaultdict
import csv
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from itertools import product
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parent / "evidence"
sys.dont_write_bytecode = True
SPEC = spec_from_file_location("rational_fma", HERE / "audit-oracle.py")
AUDIT = module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)

ARMS = ("full", "boundary")
ADAPTERS = ("radeon", "nvidia")
OPS = ("v_fma_f16", "v_fmac_f16", "v_pk_fma_f16")
ROUND = ("NearestEven", "TowardZero")
WAVE = ("guest32", "guest64")


def check_half(actual, expected):
    return actual == expected or (expected == 0x7e00 and actual & 0x7e00 == 0x7e00)


def cases(path, op, rounding):
    arithmetic = preserved = size = 0
    with path.open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            a, b, c, expected, got = (int(row[f], 16) for f in ("a", "b", "c", "expected", "observed"))
            truncated = rounding == "TowardZero"
            low = AUDIT.expect((a & 0xffff, b & 0xffff, c & 0xffff), truncated)
            assert expected & 0xffff == low and check_half(got & 0xffff, low), (path, row)
            arithmetic += 1
            if op == "v_pk_fma_f16":
                high = AUDIT.expect((a >> 16, b >> 16, c >> 16), truncated)
                assert expected >> 16 == high and check_half(got >> 16, high), (path, row)
                arithmetic += 1
            else:
                assert got >> 16 == expected >> 16 == c >> 16, (path, row)
                preserved += 1
            size += 1
    assert size == 32
    return arithmetic, preserved


def main():
    catalog = {}
    with (EVIDENCE / "shaders.tsv").open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            key = tuple(row[col] for col in ("arm", "adapter", "opcode", "rounding", "guest_wave"))
            assert key not in catalog
            catalog[key] = row
    assert set(catalog) == set(product(ARMS, ADAPTERS, OPS, ROUND, WAVE))
    totals = defaultdict(lambda: [0, 0])
    for (arm, adapter, opcode, rounding, wave), row in catalog.items():
        path = EVIDENCE / "readback" / arm / adapter / f"{opcode}-{rounding}-{wave}.tsv"
        assert sha256(path.read_bytes()).hexdigest() == row["readback_sha256"]
        n, upper = cases(path, opcode, rounding)
        totals[arm, adapter][0] += n
        totals[arm, adapter][1] += upper
        disasm = (EVIDENCE / "dxil" / f"{row['dxil_sha256']}.txt").read_text()
        branches = len(re.findall(r"^\s+br i1 ", disasm, re.M))
        assert branches == int(row["conditional_branches"])
        expected_branches = (2 if opcode == "v_pk_fma_f16" else 1) if arm == "boundary" else 0
        assert branches == expected_branches, row
        assert row["dxv"] == "PASS" and row["offline_equals_physical"] == "yes"
        if arm == "boundary":
            other = catalog["full", adapter, opcode, rounding, wave]
            assert row["dxil_sha256"] != other["dxil_sha256"]
            assert row["readback_sha256"] == other["readback_sha256"]
    for arm, adapter in product(ARMS, ADAPTERS):
        assert totals[arm, adapter] == [512, 256]
        print(f"{arm} / {adapter}: 512 arithmetic and 256 scalar upper-half checks")
    print("48 container records verified. Full and boundary readbacks are byte-identical per device.")


if __name__ == "__main__":
    main()
