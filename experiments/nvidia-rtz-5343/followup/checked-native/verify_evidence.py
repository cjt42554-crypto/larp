#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Recompute the published numeric expectations and static DXIL counts."""

from bisect import bisect_right
from collections import Counter
import csv
import math
from pathlib import Path
import re
import struct

from verify_capture import ADAPTERS, PROGRAMS, combinations


EVIDENCE = Path(__file__).resolve().parent / "evidence"


def float_bits(n):
    return struct.unpack("<I", struct.pack("<f", n))[0]


def half_nonnegative(h):
    exponent, mantissa = divmod(h, 1024)
    return math.ldexp(mantissa + (1024 if exponent else 0), (exponent - 25) if exponent else -24)


HALVES = [half_nonnegative(h) for h in range(0x7c00)] + [65536.0]
FLOORS = [float_bits(value) for value in HALVES[:-1]]
MIDPOINTS = [float_bits((lower + upper) / 2) for lower, upper in zip(HALVES, HALVES[1:])]


def reference(u):
    a, sign = u & 0x7fffffff, (u >> 16) & 0x8000
    if a >= 0x7f800000:
        half = 0x7c00 if a == 0x7f800000 else 0x7e00 | ((a & 0x7fffff) >> 13)
        return sign | half, sign | half
    lower = bisect_right(FLOORS, a) - 1
    middle = MIDPOINTS[lower]
    upper_if_needed = int(a > middle or (a == middle and (lower & 1) != 0))
    return lower | sign, (lower + upper_if_needed) | sign


def read_rows(relative):
    with (EVIDENCE / relative).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def verify_readbacks():
    entries = read_rows("gates.tsv")
    gates = {(e["role"], e["driver"], e["mode"]): e for e in entries}
    assert len(entries) == len(gates) == 8
    counts = {}
    controls = {}
    for role, driver, mode in combinations():
        gate = gates[role, driver, mode]
        active = driver == "nvidia" and mode == "on"
        assert gate["pci"] == ADAPTERS[driver] and gate["flags"] == "0x0"
        assert gate["host_nvidia"] == str(driver == "nvidia").lower()
        assert gate["env"] == ("1" if mode == "on" else "unset")
        assert gate["active"] == str(active).lower()
        rows = read_rows(f"readback/{role}-{driver}-{mode}.tsv")
        unique = set()
        summary = Counter()
        for row in rows:
            program, label = row["path"], row["class"]
            u, actual = int(row["input"], 16), int(row["result"], 16)
            key = program, label, u
            assert key not in unique
            unique.add(key)
            rtz, rne = reference(u)
            assert (rtz, rne) == (int(row["rtz"], 16), int(row["rne"], 16))
            summary[program] += 1
            if program == "mode-rne" or (role == "head" and active):
                assert actual == rne
            else:
                assert actual == rtz
            counts[role, driver, mode, program] = counts.get((role, driver, mode, program), 0) + (actual != rtz)
            if role == "head" and mode == "unset":
                controls[driver, key] = actual
            if not active or program == "mode-rne":
                assert controls[driver, key] == actual
        assert summary == {program: 268 for program in PROGRAMS}
        assert len(rows) == 804
    for program in ("packed", "mode-rtz"):
        assert counts["head", "nvidia", "on", program] == 108
        assert counts["corrected", "nvidia", "on", program] == 0
    print("6,432 physical result rows: both corrected RTX RTZ paths 0/268 wrong (head 108/268 each)")


def verify_containers():
    entries = read_rows("containers.tsv")
    records = {(e["role"], e["driver"], e["env"], e["program"]): e for e in entries}
    assert len(entries) == len(records) == 24
    for role, card, mode in combinations():
        for program in PROGRAMS:
            row = records[role, card, mode, program]
            text = (EVIDENCE / "dxil" / f"{row['sha256']}.txt").read_text()
            main = re.search(r"(?ms)^define [^\n]+\{\n(.*?)^\}", text).group(1)
            body = [line.split(";", 1)[0].strip() for line in main.splitlines()]
            assert sum(bool(line and not line.endswith(":")) for line in body) == int(row["dxil_instructions"])
            for opcode, field in (("legacyF32ToF16", "legacy_narrow"), ("legacyF16ToF32", "legacy_widen")):
                assert len(re.findall(r"call .*@dx\.op\." + opcode + r"\(", main)) == int(row[field])
            if (card, mode) != ("nvidia", "on") or program == "mode-rne":
                assert row["sha256"] == records["head", card, "unset", program]["sha256"]
    for program, expected in (("packed", (86, 56, 92)), ("mode-rtz", (62, 47, 65))):
        checked = [records[role, "nvidia", mode, program] for role, mode in
                   (("head", "unset"), ("head", "on"), ("corrected", "on"))]
        assert tuple(int(r["dxil_instructions"]) for r in checked) == expected
    print("24 compiled variants: checksums and instruction counts agree with the guarded DXIL evidence")


if __name__ == "__main__":
    verify_readbacks()
    verify_containers()
