"""Check the packaged readback evidence offline using only the standard library."""

import csv
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory


root = Path(__file__).resolve().parent
data = root / "data"
variants = ("base", "head", "step", "review")
platforms = ("radeon", "nvidia", "warp")


def table(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def byte_integrity():
    records = {
        Path(rel): digest
        for digest, rel in (row.split("  ", 1) for row in (data / "SHA256SUMS").read_text().splitlines())
    }
    actual = {p.relative_to(root) for p in data.rglob("*.tsv")}
    assert records.keys() == actual
    for rel, digest in records.items():
        assert sha256((root / rel).read_bytes()).hexdigest() == digest, rel


def validate_inputs():
    with TemporaryDirectory() as temp:
        name = Path(temp) / "inputs.tsv"
        for label in ("cases.tsv", "stress-cases.tsv"):
            args = ["--stress"] if label.startswith("stress") else []
            subprocess.run([sys.executable, str(root / "fixture/cases.py"), *args, "--output", str(name)], check=True)
            assert name.read_bytes() == (data / "inputs" / label).read_bytes(), label


def f32(bits):
    return Fraction(struct.unpack(">f", bytes.fromhex(bits))[0])


def sample_key(row):
    return tuple(row[k] for k in ("case", "type", "u_bits", "lod_bits"))


def check_point(input_file, result_path, variant, edge_matches, wide_matches):
    expected = {sample_key(r): (int(r["want_mip"]), int(r["want_x"])) for r in table(input_file)}
    observed = {}
    correct_edge = []
    strong = []
    for row in table(result_path):
        label = row["path"]
        k = sample_key(row)
        assert (int(row["want_mip"]), int(row["want_x"])) == expected[k]
        mip, x = int(row["mip"]), int(row["x"])
        assert 0 <= mip < 4 and 0 <= x < (80 >> mip)
        assert f32(row["value_bits"]) == mip * 1024 + x
        observed_path = observed.setdefault(label, {})
        assert k not in observed_path
        observed_path[k] = (mip, x)
        assert mip == expected[k][0]
        if row["type"] == "center":
            assert (mip, x) == expected[k]
        if label == "guest" and row["type"] == "edge":
            match = (mip, x) == expected[k]
            correct_edge.append(match)
            if row["case"].endswith("_full_range"):
                strong.append(match)
                assert mip == 0 and x == expected[k][1] + int(variant in ("head", "step"))
    assert set(observed) == ({"guest", "dxc"} if variant == "base" else {"guest"})
    assert all(items.keys() == expected.keys() for items in observed.values())
    if variant == "base":
        assert observed["guest"] == observed["dxc"]
    assert (len(correct_edge), sum(correct_edge)) == edge_matches
    assert (len(strong), sum(strong)) == wide_matches


def check_linear(path, variant):
    keys = set()
    rows = table(path)
    tests = ("well_below", "near_shared_edge", "well_above")
    paths = ("guest", "dxc") if variant == "base" else ("guest",)
    for row in rows:
        t = f32(row["lod_bits"])
        u = f32(row["u_bits"])
        key = (row["case"], row["path"], t)
        assert key not in keys
        keys.add(key)
        guest_x = tuple(round(u * width * 64) // 64 for width in (80, 40))
        assert guest_x == (int(row["want_fine_x"]), int(row["want_coarse_x"]))
        expected = (1 - t) * guest_x[0] + t * (1024 + guest_x[1])
        assert f32(row["want_bits"]) == expected
        fine, coarse = int(row["fine_x"]), int(row["coarse_x"])
        assert f32(row["value_bits"]) == (1 - t) * fine + t * (1024 + coarse)
        if row["case"] == "near_shared_edge":
            assert guest_x == (39, 20)
            high_step = t == Fraction(3, 4) and variant in ("step", "review")
            assert (fine, coarse) == ((40, 20) if high_step else (39, 19))
        else:
            assert (fine, coarse) == guest_x
    assert keys == {(case, p, t) for case in tests for p in paths for t in (Fraction(1, 4), Fraction(3, 4))}


def verify_captures():
    rows = table(data / "ge-point-shaders.tsv")
    by_device = {
        gpu: sorted(tuple(row[k] for k in row if k not in ("device", "spirv_sha256")) for row in rows if row["device"] == gpu)
        for gpu in ("radeon", "nvidia")
    }
    assert len(rows) == 50 and len(by_device["radeon"]) == len(by_device["nvidia"]) == 25
    assert by_device["radeon"] == by_device["nvidia"]
    for row in rows:
        shape = tuple(int(row[k]) for k in ("size_queries", "round_even", "floor"))
        match row["variant"]:
            case "base": assert shape == (0, 0, 0)
            case "head" | "step":
                assert shape == ((1, 0, 0) if row["cases"] == "minimum_lod_at_lz" else (1, 1, 0))
            case "review": assert shape == (1, 0, 1)
            case _: raise AssertionError(row)


def verify_readbacks():
    for variant, normal, wide in zip(variants, (78, 78, 19, 262), (158, 0, 19, 342), strict=True):
        for platform in platforms:
            group = data / platform / variant
            check_point(data / "inputs/cases.tsv", group / "point.tsv", variant, (262, normal), (0, 0))
            strong = 158 if variant in ("base", "review") else 0
            check_point(data / "inputs/stress-cases.tsv", group / "wide-point.tsv", variant, (342, wide), (158, strong))
            check_linear(group / "mip-linear.tsv", variant)
            for name in ("point", "wide-point", "mip-linear"):
                assert (group / f"{name}.tsv").read_bytes() == (data / f"radeon/{variant}/{name}.tsv").read_bytes()


if __name__ == "__main__":
    byte_integrity()
    validate_inputs()
    verify_captures()
    verify_readbacks()
    print("Raw readbacks, input generation, per-case arithmetic, captured shader metadata and three-platform parity verified.")
