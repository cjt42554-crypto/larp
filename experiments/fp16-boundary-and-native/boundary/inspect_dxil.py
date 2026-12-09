#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify each emitted shader and count the branches and calls before the driver."""

import argparse
from hashlib import sha256
from pathlib import Path
import re
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("root", type=Path)
parser.add_argument("--dxc", default="dxc")
parser.add_argument("--dxv", default="dxv")
args = parser.parse_args()


def inspect(path):
    DXV = subprocess.run([args.dxv, path], text=True, capture_output=True, check=True)
    assert "Validation succeeded" in DXV.stdout + DXV.stderr, path
    ll = subprocess.check_output([args.dxc, "-dumpbin", path], text=True)
    counts = (
        len(re.findall(r"^\s+br i1 ", ll, re.MULTILINE)),
        len(re.findall(r" = phi i32 ", ll)),
        len(re.findall(r"@dx\.op\.tertiary\.f32\(i32 46", ll)),
        len(re.findall(r" = fmul ", ll)),
    )
    path.with_suffix(".ll").write_text(ll)
    return counts


print("adapter\tshader\tvariant\tbytes\tcond_branch\tint_phi\tfmad\tfmul\tsha256")
for adapter in ("radeon", "nvidia"):
    root = args.root / adapter
    names = sorted(path.relative_to(root / "base") for path in (root / "base").rglob("*.dxil"))
    assert len(names) == 12
    for name in names:
        before, after = (root / variant / name for variant in ("base", "candidate"))
        a, b = inspect(before), inspect(after)
        assert a[2] == b[2], name
        if not a[2]:
            assert before.read_bytes() == after.read_bytes(), name
        else:
            assert b[0] - a[0] == b[1] - a[1] == a[2], (name, a, b)
        for variant, path, counts in (("base", before, a), ("candidate", after, b)):
            content = path.read_bytes()
            columns = (adapter, name, variant, len(content), *counts, sha256(content).hexdigest())
            print("\t".join(map(str, columns)))
