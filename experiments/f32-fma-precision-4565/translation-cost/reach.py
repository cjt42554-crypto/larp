#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Count precise calls and compare the emitted functions and containers."""

import argparse
import csv
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile

from measure import FIXTURES, HERE, VARIANTS


def inspect(source, signed, args):
    if args.dxv:
        validation = subprocess.run([args.dxv, f"-o={signed}", source], check=True, capture_output=True, text=True)
        assert "Validation succeeded" in validation.stdout + validation.stderr
        assert signed.read_bytes() == source.read_bytes(), source
    dump = subprocess.check_output([args.dxc, "-dumpbin", source], text=True)
    body = re.search(r"^define void @main\(\).*?^\}$", dump, re.M | re.S).group(0)
    lines = body.splitlines()
    fmad = [line for line in lines if "@dx.op.tertiary.f32(i32 46," in line]
    marked = [line for line in lines if "!dx.precise " in line]
    assert all(line in fmad for line in marked), source
    normalized = re.sub(r", !dx\.precise !\d+", "", body)
    return source.read_bytes(), len(fmad), len(marked), normalized


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=HERE / "results")
    parser.add_argument("--dxc", default="dxc")
    parser.add_argument("--dxv")
    args = parser.parse_args()
    rows = []
    with tempfile.TemporaryDirectory() as temp:
        signed = Path(temp) / "signed.dxil"
        for fixture, targets in FIXTURES.items():
            a, b = [inspect(args.results / variant / f"{fixture}.dxil", signed, args) for variant in VARIANTS]
            assert a[1] == b[1] == targets and a[2] == 0 and b[2] == targets, fixture
            assert a[3] == b[3], fixture
            if targets == 0:
                assert a[0] == b[0], fixture
            rows.append([fixture, targets, a[2], b[2], len(a[0]), len(b[0]), a[3] == b[3], a[0] == b[0],
                         *(hashlib.sha256(row[0]).hexdigest() for row in (a, b))])

    with (args.results / "reach.tsv").open("w", newline="", encoding="utf-8") as out:
        table = csv.writer(out, delimiter="\t", lineterminator="\n")
        table.writerow(["fixture", "f32_fmad_calls", "base_marked", "candidate_marked", "base_bytes",
                        "candidate_bytes", "body_equal_after_removing_marker", "container_equal",
                        "base_sha256", "candidate_sha256"])
        table.writerows(rows)
    print(f"Confirmed {sum(row[3] for row in rows)} precise calls across {len(rows)} fixtures.")


if __name__ == "__main__":
    main()
