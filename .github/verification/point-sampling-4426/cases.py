"""Emit input cases for a 4-level D3D12 point sampler readback."""

import csv
import runpy
from fractions import Fraction as Q
from pathlib import Path
from struct import pack, unpack


root = Path(__file__).resolve().parent
oracle_path = root / "sample-lod-4426.py"
if not oracle_path.exists():
    oracle_path = root.parent / oracle_path.name
oracle = runpy.run_path(str(oracle_path))
WIDTHS = oracle["WIDTHS"]
actual_mip = oracle["actual_mip"]
guest_sample = oracle["guest_sample"]
f32 = oracle["f32"]


def bits(number):
    return f"{unpack('<I', pack('<f', float(number)))[0]:08x}"


with (root / "cases.tsv").open("w", newline="") as out:
    writer = csv.writer(out, delimiter="\t", lineterminator="\n")
    writer.writerow(("case", "type", "opcode", "bias256", "min256", "max256", "u_bits", "lod_bits", "want_mip", "want_x"))
    for case in oracle["CASES"]:
        mip = actual_mip(case)
        width = WIDTHS[mip]
        pad = Q(3, 256) if case.overshoot else Q(7, 1024)
        centers = (f32((Q(k) + Q(1, 2)) / width) for k in (0, width // 2, width - 1))
        edges = (f32((Q(k) - pad) / width) for k in range(1, width))
        for row_type, coords in (("center", centers), ("edge", edges)):
            for u in coords:
                assert 0 < u < 1
                writer.writerow((case.name, row_type, "lz" if case.zero_level else "l", int(case.bias * 256),
                                 int(case.minimum * 256), int(case.maximum * 256), bits(u), bits(case.named),
                                 mip, guest_sample(u, width)))
