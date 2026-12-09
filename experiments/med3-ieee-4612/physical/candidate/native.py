#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Extend the native reference with constant-bound cases and canonical modifiers."""

import argparse
import csv
import hashlib
from itertools import product
from pathlib import Path
import re
import subprocess

from vectors import MODIFIERS, med3_instruction, modifier_cases, native_constant_cases
from hip_readback import driver


HERE = Path(__file__).resolve().parent
REGISTER_LIST = re.compile(
    r"(?m)^\s*v_med3_f32\s+(v\d+),\s*(v\d+),\s*(v\d+),\s*(v\d+)[ \t]*$"
)


def build(args, shape, formats, modifier):
    dest = args.out / shape
    dest.mkdir(parents=True, exist_ok=True)
    with (dest / "manifest.tsv").open("w", newline="") as stream:
        manifest = csv.writer(stream, delimiter="\t", lineterminator="\n")
        manifest.writerow(("wave", "ieee", "dx10", "denorm", "code_object", "sha256", "med3_encoding"))
        for ieee in (0, 1):
            # Test output modifiers with both settings of guest DX10_CLAMP.
            for dx10, denorm in product((0, 1) if modifier else (0,), (0, 3)):
                name = f"w32-i{ieee}-x{dx10}-d{denorm}"
                template = (args.reference / f"{name}.s").read_text()
                match, = REGISTER_LIST.finditer(template)
                dst, *inputs = match.groups()
                words = [fmt.format(reg) for fmt, reg in zip(formats, inputs, strict=True)]
                line = med3_instruction(dst, words, modifier)
                source = template[:match.start()] + f"\n\t{line}" + template[match.end():]
                assembly, obj, hsaco = (dest / f"{name}.{ext}" for ext in ("s", "o", "hsaco"))
                assembly.write_text(source)
                subprocess.run([args.clang, "--target=amdgcn-amd-amdhsa", "-mcpu=gfx1036",
                                "-mno-wavefrontsize64", "-c", assembly, "-o", obj], check=True)
                subprocess.run([args.lld, "-flavor", "gnu", "-shared", obj, "-o", hsaco], check=True)
                disasm = subprocess.check_output([args.objdump, "-d", "--mcpu=gfx1036", hsaco], text=True)
                (dest / f"{name}.dis").write_text(disasm)
                encoding, = [entry.strip() for entry in disasm.splitlines() if "v_med3_f32" in entry]
                assert encoding.split("//")[0].strip() == line, (encoding, line)
                manifest.writerow((32, ieee, dx10, denorm, hsaco.name,
                                   hashlib.sha256(hsaco.read_bytes()).hexdigest(), encoding.replace("\t", " ")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "run"))
    parser.add_argument("--reference", type=Path, default=HERE.parent / "build")
    parser.add_argument("--out", type=Path, default=HERE / "native")
    parser.add_argument("--clang", default="clang++-21")
    parser.add_argument("--lld", default="lld")
    parser.add_argument("--objdump", default="llvm-objdump-21")
    args = parser.parse_args()
    if args.action == "build":
        for shape, formats, modifier in MODIFIERS:
            build(args, shape, formats, modifier)
        return

    outputs = args.out / "results"
    outputs.mkdir(parents=True, exist_ok=True)
    presets = [f"w32-i{i}-x0-d{d}" for i, d in product((0, 1), (0, 3))]
    driver(args.reference, outputs / "constant-bounds.tsv", 0, presets, probe_cases=native_constant_cases())
    for shape, _, _ in MODIFIERS:
        print(shape, flush=True)
        driver(args.out / shape, outputs / f"{shape}.tsv", 0, None, probe_cases=modifier_cases())


if __name__ == "__main__":
    main()
