#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate the containers and verify that the ordered residual stays live in DXIL."""

import argparse
import csv
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile


SSA = r"%\d+"
ASSIGNMENT = re.compile(rf"^\s+({SSA}) = ([^;\n]+)", re.M)
FMAD = re.compile(rf"call float @dx\.op\.tertiary\.f32\(i32 46, float ({SSA}), float ({SSA}), float ({SSA})\)")
ORDER = re.compile(rf"fcmp olt float ({SSA}), ({SSA})")
FABS = re.compile(rf"call float @dx\.op\.unary\.f32\(i32 6, float ({SSA})\)")


def result(defs, expression):
    found = [name for name, actual in defs.items() if actual == expression]
    assert len(found) == 1, (expression, found)
    return found[0]


def have_ordered_graph(defs, chains):
    sorts = [(name, match.groups()) for name, expr in defs.items() if (match := ORDER.fullmatch(expr))]
    assert len(sorts) == chains, sorts
    for key, (abs_p, abs_c) in sorts:
        p = FABS.fullmatch(defs[abs_p]).group(1)
        c = FABS.fullmatch(defs[abs_c]).group(1)
        a, b = re.fullmatch(rf"fmul float ({SSA}), ({SSA})", defs[p]).groups()
        s = result(defs, f"call float @dx.op.tertiary.f32(i32 46, float {a}, float {b}, float {c})")
        hi = result(defs, f"select i1 {key}, float {c}, float {p}")
        lo = result(defs, f"select i1 {key}, float {p}, float {c}")
        z = result(defs, f"fsub float {s}, {hi}")
        error = result(defs, f"fsub float {lo}, {z}")
        abs_error = result(defs, f"call float @dx.op.unary.f32(i32 6, float {error})")
        result(defs, f"fcmp ogt float {abs_error}, 0.000000e+00")


def inspect(args, label, variant, vendor, temp):
    file = args.runs / variant / vendor / f"{label}.dxil"
    raw = file.read_bytes()
    signed = temp / "validated.dxil"
    validation = subprocess.run([args.dxv, f"-o={signed}", file], check=True, capture_output=True, text=True)
    assert "Validation succeeded" in validation.stdout + validation.stderr and raw == signed.read_bytes(), file
    assembly = subprocess.check_output([args.dxc, "-dumpbin", file], text=True)
    (file.parent / f"{label}.ll").write_text(assembly, encoding="utf-8")
    wave = 64 if vendor == "amd" else 32
    assert f"WaveSize={wave}" in assembly, file
    defs = {name: expr.strip() for name, expr in ASSIGNMENT.findall(assembly)}
    assert not re.search(r"\b(?:fadd|fsub|fmul|fcmp) (?:fast|reassoc|nsz|nnan|ninf|contract)\b", assembly), file

    chains = 0 if label == "lane-control" else (2 if label.startswith("v_pk") else 1)
    def count(pattern):
        return sum(bool(pattern.match(expr)) for expr in defs.values())

    fmad = count(FMAD)
    fsub = count(re.compile(r"fsub float "))
    fadd = count(re.compile(r"fadd float "))
    fabs = count(FABS)
    cmp = count(ORDER)
    assert fmad == chains, file
    if variant == "ordered":
        have_ordered_graph(defs, chains)
        assert (fsub, fadd) == (2 * chains, 0), file
    else:
        assert (fsub, fadd) == (4 * chains, chains), file
    return [variant, vendor, label, wave, len(raw), fmad, fsub, fadd, fabs, cmp, hashlib.sha256(raw).hexdigest()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, help="directory with two-sum and ordered emission subdirectories")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dxc", default="dxc")
    parser.add_argument("--dxv", default="dxv")
    args = parser.parse_args()
    shaders = ["lane-control", *(f"{op}-{mode}" for op in ("v_fma_f16", "v_fmac_f16", "v_pk_fma_f16")
                                  for mode in ("rne", "rtz"))]
    rows = []
    with tempfile.TemporaryDirectory() as folder:
        for vendor in ("amd", "nvidia"):
            for variant in ("two-sum", "ordered"):
                rows.extend(inspect(args, label, variant, vendor, Path(folder)) for label in shaders)
    with args.output.open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output, delimiter="\t", lineterminator="\n")
        writer.writerow(["variant", "host_profile", "shader", "wave", "dxil_bytes", "fmad", "fsub", "fadd",
                         "fabs", "magnitude_cmp", "sha256"])
        writer.writerows(rows)
    print(f"Verified {len(rows)} DXIL containers, including all ordered residual SSA chains.")


if __name__ == "__main__":
    main()
