"""Verify real pixel readbacks using exact affine values and IEEE binary16 rounding."""

import argparse
from collections import Counter
import csv
from fractions import Fraction as Q
from pathlib import Path
from struct import pack, unpack


root = Path(__file__).resolve().parent
roles = ("base", "split", "overlap")
links = ("vs-ps", "vs-gs-ps")
clear_tag = "c49a4000"


def tsv(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source, delimiter="\t"))


def raw_float(bits):
    return Q(unpack(">f", bytes.fromhex(bits))[0])


def halves(row):
    return tuple(int(raw_float(row[key])) for key in ("lo_bits", "hi_bits"))


def analytical(field, x, y):
    ndc_x = Q(2*x + 1, 8) - 1
    ndc_y = 1 - Q(2*y + 1, 4)
    if field == 0:
        return Q(3, 4) + ndc_x + ndc_y / 4
    if field == 1:
        return 1 + ((1 + ndc_x) + (ndc_y - 1) / 2) / 1024
    return (1 + ndc_x + ndc_y) / 16777216


def narrow(value, truncate=False):
    encoded = pack(">e", float(value))
    bits = int.from_bytes(encoded, "big")
    if truncate:
        rounded = Q(unpack(">e", encoded)[0])
        bits -= abs(rounded) > abs(value)
    return bits


def adjust(value, modifiers):
    _, clamp, omod = modifiers
    adjusted = value * (Q(1), Q(2), Q(4), Q(1, 2))[omod]
    if clamp:
        adjusted = max(Q(0), min(Q(1), adjusted))
    return adjusted


def expected_halves(raw, modifiers, truncate=False):
    high, _, _ = modifiers
    bits = narrow(adjust(raw, modifiers), truncate)
    return (0x1234, bits) if high else (bits, 0xbeef)


def run(path, variants):
    samples = {}
    for row in tsv(path):
        key = row["case"], int(row["field"]), row["linkage"], int(row["x"]), int(row["y"])
        per_pixel = samples.setdefault(key, {})
        assert row["path"] in ("dxc", "guest") and row["path"] not in per_pixel
        assert clear_tag not in (row["lo_bits"], row["hi_bits"])
        assert all(0 <= raw_float(row[k]) <= 65535 and raw_float(row[k]).denominator == 1
                   for k in ("lo_bits", "hi_bits"))
        per_pixel[row["path"]] = row
    assert samples.keys() == {(case, f, link, x, y) for case in variants for f in range(3)
                               for link in links for x in range(8) for y in range(4)}
    assert all(rows.keys() == {"dxc", "guest"} for rows in samples.values())
    return samples


def evaluate(results, adapter, variants, role):
    samples = run(results / adapter / role / "readback.tsv", variants)
    count = Counter()
    by_case = Counter()
    for (name, field, linkage, x, y), paths in samples.items():
        guest, control = paths["guest"], paths["dxc"]
        want = expected_halves(analytical(field, x, y), variants[name])
        raw = raw_float(control["aux0_bits"])
        host_want = expected_halves(raw, variants[name])
        count["raster_input"] += raw != analytical(field, x, y)
        count["dxc_rne_mismatch"] += halves(control) != host_want
        count["dxc_rtz_mismatch"] += halves(control) != expected_halves(raw, variants[name], truncate=True)
        count["guest_analytic"] += halves(guest) != want
        count["guest_dxc"] += halves(guest) != halves(control)
        baseline_want = expected_halves(raw, (0, 0, 0))
        count["guest_previous"] += halves(guest) != baseline_want
        count["early_differs"] += host_want != expected_halves(Q(unpack(">e", pack(">e", float(raw)))[0]), variants[name])
        row_class = "zero_omod" if variants[name][2] == 0 else "raw_nonzero_omod"
        by_case[row_class, "samples"] += 1
        by_case[row_class, "mismatches"] += halves(guest) != host_want
        if linkage == links[0]:
            other = samples[name, field, links[1], x, y]
            assert halves(guest) == halves(other["guest"])
            assert control["aux0_bits"] == other["dxc"]["aux0_bits"]
        assert (guest["lo_bits"], guest["hi_bits"]) == (guest["aux0_bits"], guest["aux1_bits"])
    assert by_case["zero_omod", "samples"] == 768 and by_case["raw_nonzero_omod", "samples"] == 960
    assert min(count["dxc_rne_mismatch"], count["dxc_rtz_mismatch"]) == 0
    print(adapter, role, len(samples), dict(count), dict(by_case))
    return samples, count, by_case


def verify_packaged_warp():
    physical = {(row["source_role"], row["file"]): row["sha256"] for row in tsv(root / "data/dxil.tsv")
                if row["source_role"] in roles}
    logs = tsv(root / "data/warp-dxil.tsv")
    native = {(row["source_role"], row["file"]): row["sha256"] for row in logs}
    assert len(logs) == len(native) == 27
    assert native == physical
    for role in roles:
        warp = root / "results" / "warp" / role / "readback.tsv"
        amd = root / "results" / "radeon" / role / "readback.tsv"
        assert warp.read_bytes() == amd.read_bytes()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=root / "results")
    parser.add_argument("adapter", nargs="+")
    args = parser.parse_args()
    if "warp" in args.adapter and args.results.resolve() == (root / "results").resolve():
        verify_packaged_warp()
    variants = {row["case"]: tuple(int(row[field]) for field in ("high", "clamp", "omod"))
                for row in tsv(root / "fixture/cases.tsv")}
    for adapter in args.adapter:
        by_role = {r: evaluate(args.results, adapter, variants, r) for r in roles}
        base, base_counts, base_cases = by_role["base"]
        split, split_counts, split_cases = by_role["split"]
        overlap, _, overlap_cases = by_role["overlap"]
        assert base_counts["guest_previous"] == 0
        assert split_counts["early_differs"] > 0
        for mode in ("zero_omod", "raw_nonzero_omod"):
            assert base_cases[mode, "mismatches"] > 0
            assert split_cases[mode, "mismatches"] == overlap_cases[mode, "mismatches"] == 0
        for k, paths in split.items():
            assert halves(paths["guest"]) == halves(overlap[k]["guest"])
            assert paths["dxc"] == overlap[k]["dxc"] == base[k]["dxc"]
