#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Replay all published point-sampler captures against exact coordinate arithmetic."""

from collections import Counter, defaultdict
import csv
from fractions import Fraction
from pathlib import Path
import struct


ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
ADAPTERS = ("radeon", "nvidia")
REVISIONS = ("parent", "merged", "main", "center")
ORDINARY = {"edge", "below1024", "below560", "below480", "below256"}
KEY_FIELDS = ("setup", "class", "u", "width", "lod", "bias256", "min_mip", "max_mip")


def read_tsv(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def binary32(bits):
    return struct.unpack(">f", int(bits, 16).to_bytes(4, "big"))[0]


def reference(key):
    _, _, bits, width, lod, bias, lo, hi = key
    lod = Fraction(lod) + Fraction(int(bias), 256)
    mip = min(2, int(min(max(lod, int(lo)), int(hi)) + Fraction(1, 2)))
    assert str(80 >> mip) == width
    scaled = Fraction(binary32(bits)) * int(width)
    return mip, round(256 * scaled) // 256


def read_d3d12(adapter, role):
    rows = defaultdict(dict)
    for row in read_tsv(RESULTS / adapter / f"{role}.tsv"):
        case = tuple(row[field] for field in KEY_FIELDS)
        assert case not in rows[row["path"]], (role, row)
        got = int(row["selected_mip"]), int(row["selected_x"])
        mip, expected = reference(case)
        assert (mip, expected) == (int(row["expected_mip"]), int(row["expected_x"]))
        assert got[0] == mip, (adapter, role, case, got)
        rows[row["path"]][case] = got
    paths = {"guest_plain", "guest_listed"}
    if role == "main":
        paths.update({"dxc_plain", "dxc_shifted", "dxc_center"})
    assert set(rows) == paths
    control = rows["guest_plain"]
    assert len(control) == 3160
    assert len([case for case in control if case[1] in ORDINARY]) == 1760
    assert all(path.keys() == control.keys() for path in rows.values())
    return rows


def read_native():
    result = Counter()
    plain = {}
    for row in read_tsv(RESULTS / "native.tsv"):
        trunc = int(row["trunc"])
        width = int(row["width"])
        coord = Fraction(binary32(row["u"]))
        scaled = coord * width
        assert (row["group"], row["lod"]) == (str(width), "00000000")
        assert (row["min_mip"], row["max_mip"], row["bias_over_256"], row["mip_filter"]) == ("0", "0", "0", "1")
        assert [int(row[f"w{i}"], 16) for i in range(4)] == [0x92 | trunc << 27, 0, 1 << 26, 0x80]
        assert row["hip_sample"] == row["native_hip_sampler"]
        want = int(scaled) if trunc else round(256 * scaled) // 256
        got = binary32(row["native_fixture_sampler"])
        assert got == want, (row, want)
        assert binary32(row["hip_sample"]) == round(256 * scaled) // 256
        result[trunc] += 1
        if not trunc:
            key = (width, row["case"], row["u"])
            assert key not in plain
            plain[key] = int(got)
    assert result == {0: 1236, 1: 1236}
    return plain


def mismatches(path):
    errors = Counter(case[1] for case, got in path.items() if got != reference(case))
    return sum(errors[key] for key in ORDINARY), errors.total()


def verify():
    native = read_native()
    print("native | TRUNC_COORD clear 1236/1236 | set 1236/1236")
    print("adapter role path original_wrong expanded_wrong")
    for adapter in ADAPTERS:
        views = {role: read_d3d12(adapter, role) for role in REVISIONS}
        main = views["main"]
        plain = main["guest_plain"]
        shifted = main["guest_listed"]
        centered = views["center"]["guest_listed"]
        assert plain == main["dxc_plain"]
        assert shifted == main["dxc_shifted"]
        assert centered == main["dxc_center"]
        assert all(view["guest_plain"] == plain for view in views.values())
        assert views["parent"]["guest_listed"] == plain
        assert views["merged"]["guest_listed"] == shifted
        assert set(native) == {(int(case[3]), case[1], case[2]) for case in plain}
        for case, (mip, _) in plain.items():
            assert native[int(case[3]), case[1], case[2]] == reference(case)[1]
            assert mip == reference(case)[0]
        for role, view in views.items():
            for path, readback in view.items():
                initial, expanded = mismatches(readback)
                print(adapter, role, path, initial, expanded)
        assert mismatches(centered) == (0, 198)
        case = ("l0", "below480", "3c4c5f92", "80", "0", "0", "0", "2")
        assert native[80, "below480", "3c4c5f92"] == 0
        if adapter == "radeon":
            assert (plain[case], shifted[case]) == ((0, 0), (0, 1))
            assert mismatches(plain) == (0, 0)
            assert mismatches(shifted) == (548, 1050)
            assert all(shifted[case][1] - reference(case)[1] in (0, 1) for case in shifted)
        else:
            assert mismatches(plain)[1] == 1536
            assert mismatches(shifted) == (0, 476)


if __name__ == "__main__":
    verify()
