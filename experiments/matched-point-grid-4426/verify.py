"""Check the exact-input parity, sentinel values, and native-to-host comparison."""

import csv
from hashlib import sha256
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory


root = Path(__file__).resolve().parent
data = root / "data"
variants = ("parent", "original", "revised")
keys = ("group", "case", "width", "edge", "trunc", "mip_filter", "u", "v", "lod")
hashes = (data / "SHA256SUMS").read_text().splitlines()
recorded = set()
for line in hashes:
    digest, rel = line.split("  ", 1)
    recorded.add(rel)
    assert sha256((root / rel).read_bytes()).hexdigest() == digest, rel
assert recorded == {p.relative_to(root).as_posix() for p in data.rglob("*.tsv")}


def read(path):
    with path.open(newline="") as src:
        return list(csv.DictReader(src, delimiter="\t"))


def tag(row):
    return tuple(row[name] for name in keys)


def upload_value(x, y):
    return struct.pack(">f", x + 128*y).hex()


inputs = read(data / "inputs.tsv")
for row in inputs:
    row["trunc"] = str(int(row["w0"], 16) >> 27 & 1)
    row["mip_filter"] = str(int(row["w2"], 16) >> 26 & 3)
    assert int(row["w0"], 16) in (0x92, 0x08000092)
    assert row["w1"] == row["w3"] == row["lod"] == "00000000"
    assert int(row["w2"], 16) in (0, 0x04000000)
expected = {tag(r): r for r in inputs}
assert len(expected) == 400
assert sum(r["native_bits"] != "-" for r in inputs) == 392
with TemporaryDirectory() as temp:
    regenerated = Path(temp) / "inputs.tsv"
    subprocess.run([sys.executable, str(root / "fixture/inputs.py"), str(data / "native-refined.tsv"),
                    str(regenerated)], check=True)
    assert regenerated.read_bytes() == (data / "inputs.tsv").read_bytes()

captures = read(data / "captures.tsv")
assert len(captures) == 26
assert {r["device"] for r in captures} == {"radeon", "nvidia"}
for row in captures:
    unshifted = row["revision_role"] == "parent" or all(s.endswith("trunc1") for s in row["shader_cases"].split(","))
    assert int(row["size_queries"]) == int(not unshifted)

for gpu, mismatch_counts in (("radeon", (0, 32, 70)), ("nvidia", (46, 6, 54))):
    unshifted = {}
    for variant, mismatch_count in zip(variants, mismatch_counts, strict=True):
        readbacks = read(data / gpu / f"{variant}.tsv")
        guest = {tag(r): r for r in readbacks if r["path"] == "guest"}
        assert guest.keys() == expected.keys()
        assert len(readbacks) == (800 if variant == "parent" else 400)
        assert all(r["native_bits"] == expected[k]["native_bits"] for k, r in guest.items())
        for k, row in guest.items():
            x, y = int(row["x"]), int(row["y"])
            assert x < int(row["width"])
            assert y == (2 if row["case"] == "row2-center" else 0)
            assert row["d3d_bits"] == upload_value(x, y)
            if row["case"] == "row2-center":
                assert x == int(row["edge"]) - 1
            no_mip_key = (row["group"].removesuffix("-point-mip"), *k[1:5], "0", *k[6:])
            assert row["d3d_bits"] == guest[no_mip_key]["d3d_bits"]
            if row["trunc"] == "1":
                if variant == "parent":
                    unshifted[k] = row["d3d_bits"]
                else:
                    assert row["d3d_bits"] == unshifted[k]
        if variant == "parent":
            dxc = {tag(r): r["d3d_bits"] for r in readbacks if r["path"] == "dxc"}
            assert dxc == {k: r["d3d_bits"] for k, r in guest.items()}
        clear = [r for r in guest.values() if r["native_bits"] != "-" and r["trunc"] == "0"]
        matches = [r["native_bits"] == r["d3d_bits"] for r in clear]
        assert len(clear) == 196 and len(clear) - sum(matches) == mismatch_count
        print(f"{gpu:6s} {variant:8s} {sum(matches):3d}/196 clear-bit native matches")
