#!/usr/bin/env python3
"""Replay the pinned eight suite summaries and the GPU extent oracle offline."""

from collections import defaultdict
import csv
import math
from pathlib import Path
import re
import struct
import sys

data = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "data"
adapters = {"radeon": "1002:13c0", "nvidia": "10de:2d59"}
builds = ("main", "warp", "ray", "combined")
modes = ("dynamic", "zero")
magnitudes = (0, 1, 2, 0x00400000, 0x007fffff, 0x00800000, 0x00800001, 0x3f800000,
              0x7f800000, 0x7fc00000, 0x7f800001)
words = {value | sign for value in magnitudes for sign in (0, 0x80000000)}

def rows(name):
    with (data / name).open() as file:
        return list(csv.DictReader(file, delimiter="\t"))

def float32(bits):
    return struct.unpack(">f", bits.to_bytes(4, "big"))[0]

def want(lo, hi, case):
    lo_float = float32(lo)
    kept = lo if lo_float > 0 else 0
    coordinates_ordered = not case.startswith(("nan_origin", "nan_direction"))
    return int(coordinates_ordered and not math.isnan(lo_float) and float32(kept) <= float32(hi)), kept

suites = rows("suite-summary.tsv")
assert len(suites) == 8
for device in adapters:
    main_passed, failures = (160, 5) if device == "radeon" else (164, 1)
    matched = {r["tree"]: r for r in suites if r["adapter"] == device}
    assert set(matched) == set(builds)
    for role, added in zip(builds, (0, 1, 1, 2)):
        row = matched[role]
        assert int(row["passed"]) == main_passed + added
        assert int(row["failed"]) == failures and int(row["ignored"]) == 4
        assert row["failure_tests"] == matched["main"]["failure_tests"]
        assert len(set(row["failure_tests"].split(","))) == failures
    print(f"{device} all four shader suites retain the same {failures} baseline failures")

warp = rows("warp-selection.tsv")
assert len(warp) == 2
for row in warp:
    assert row["pci_id"] == adapters[row["adapter"]] and int(row["observed_flags"], 16) == 0
    assert row["selection"] == "rejected" and row["test_passed"] == "1"
    assert "returning first hardware adapter" in row["dxvk_enumeration"]
print("Both explicit WARP selections rejected the physical adapter returned by DXVK")

captures = defaultdict(list)
for r in rows("readbacks.tsv"):
    key = r["role"], r["pci_id"], r["tmin_mode"]
    captures[key].append((r["case"], int(r["input_tmin_bits"], 16), int(r["input_tmax_bits"], 16),
                          int(r["gpu_valid"]), int(r["gpu_tmin_bits"], 16)))
assert set(captures) == {(r, d, m) for r in ("main", "combined") for d in adapters.values() for m in modes}
runs = {(r["role"], r["pci_id"], r["tmin_mode"]): r for r in rows("ray-runs.tsv")}
assert set(runs) == set(captures)
for role, pci, mode in captures:
    record = runs[role, pci, mode]
    assert adapters[record["adapter"]] == pci
    assert int(record["adapter_flags"], 16) == 0 and record["dxv"] == "accepted"
    assert record["test_exit"] == ("101" if role == "main" else "0")
    assert re.fullmatch("[0-9a-f]{64}", record["dxil_sha256"])
    other_pci = next(d for d in adapters.values() if d != pci)
    assert record["dxil_sha256"] == runs[role, other_pci, mode]["dxil_sha256"]
    dataset = captures[role, pci, mode]
    assert len(dataset) == int(record["readback_count"]) == 511
    assert dataset == captures[role, other_pci, mode]
    grid = [(lo, hi, valid, bits) for case, lo, hi, valid, bits in dataset if case == "bounds_matrix"]
    assert len(grid) == 484 and {(lo, hi) for lo, hi, _, _ in grid} == {(lo, hi) for lo in words for hi in words}
    values = grid if mode == "dynamic" else sorted({(0, hi, valid, bits) for _, hi, valid, bits in grid})
    assert len(values) == (484 if mode == "dynamic" else 22)
    wrong = sum((valid, bits) != want(lo, hi, "bounds_matrix") for lo, hi, valid, bits in values)
    assert wrong == ({"dynamic": 128, "zero": 4}[mode] if role == "main" else 0)
    if role == "combined":
        for case, lo, hi, valid, bits in dataset:
            assert (valid, bits) == want(lo if mode == "dynamic" else 0, hi, case), (case, lo, hi, valid, bits)
    named = {case: (valid, bits) for case, _, _, valid, bits in dataset if case != "bounds_matrix"}
    assert len(named) == 27
    if mode == "dynamic":
        assert named["positive_denorm_interval_preserved"] == ((1, 0) if role == "main" else (1, 1))
        assert named["reversed_positive_denorm_interval_rejected"] == ((1, 0) if role == "main" else (0, 2))
    assert named["negative_denorm_tmax_rejected"] == ((1, 0) if role == "main" else (0, 0))
    print(f"{role} {pci} {mode} {wrong}/{len(values)} numerical differences")
print("4,088 raw readbacks, all witnesses and eight DXV results verified")
