#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate the ordered input sets and the GFX10 MED3 instructions."""

import argparse
import csv
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cases import NEG, NI, NZ, PI, POS, PZ, Q1, Q2, S1, S2, cases


CONSTANTS = (
    ("clamp-first", (None, NEG, POS)),
    ("clamp-middle", (NEG, None, POS)),
    ("clamp-last", (NEG, POS, None)),
    ("clamp-reversed", (None, POS, NEG)),
    ("zero-first", (None, NZ, PZ)),
    ("zero-last", (NZ, PZ, None)),
    ("unit-first", (None, PZ, POS)),
)
MODIFIERS = (
    ("abs-first", ("|{}|", "{}", "{}"), ""),
    ("neg-third", ("{}", "{}", "-{}"), ""),
    ("scale-only", ("{}", "{}", "{}"), " mul:2"),
    ("abs-neg-scale", ("|{}|", "-{}", "-|{}|"), " mul:2"),
    ("abs-neg-omod-clamp", ("|{}|", "-{}", "-|{}|"), " clamp mul:2"),
)
BOUNDS_CASES = (
    ("negative-infinity", NI),
    ("below-bounds", 0xc0000000),
    ("negative-bound", NEG),
    ("negative-interior", 0xbf000000),
    ("negative-min-normal", 0x80800000),
    ("negative-subnormal", 0x80000001),
    ("negative-zero", NZ),
    ("positive-zero", PZ),
    ("positive-subnormal", 0x00000001),
    ("positive-min-normal", 0x00800000),
    ("positive-interior", 0x3f000000),
    ("positive-bound", POS),
    ("above-bounds", 0x40000000),
    ("positive-infinity", PI),
    ("positive-qnan", Q1),
    ("negative-qnan", Q2),
    ("positive-snan", S1),
    ("negative-snan", S2),
)
ASM_BOUNDS = {NEG: "-1.0", POS: "1.0", PZ: "0", NZ: "v4", None: "v1"}


def modifier_cases():
    return list(cases()) + [
        ("positive-fraction-with-neg", (0x3e800000, 0xbe800000, 0x3f400000)),
        ("positive-fraction", (0x3e800000, 0x3ec00000, 0x3f400000)),
        ("upper-clamp", (0x3f400000, 0xbf400000, 0x3f000000)),
        ("above-clamp", (0x40000000, 0xc0000000, 0x3f000000)),
    ]


def med3_instruction(destination, inputs, modifier):
    return f"v_med3_f32 {destination}, {', '.join(inputs)}{modifier}"


def shader_specs():
    registers = ("v1", "v2", "v3")
    yield "dynamic", [med3_instruction("v0", registers, "")], list(cases())
    for name, bounds in CONSTANTS:
        source = ["v_mov_b32 v4, 0x80000000"] if NZ in bounds else []
        source.append(med3_instruction("v0", [ASM_BOUNDS[x] for x in bounds], ""))
        yield name, source, [(label, (value, 0, 0)) for label, value in BOUNDS_CASES]
    for name, formats, output in MODIFIERS:
        operands = [fmt.format(reg) for fmt, reg in zip(formats, registers, strict=True)]
        yield name, [med3_instruction("v0", operands, output)], modifier_cases()


def native_constant_cases():
    return [(f"{name}.{label}", tuple(value if word is None else word for word in bounds))
            for name, bounds in CONSTANTS for label, value in BOUNDS_CASES]


def words(assembly, llvm_mc):
    obj = subprocess.run(
        [llvm_mc, "--triple=amdgcn-amd-amdhsa", "--mcpu=gfx1036", "--show-encoding"],
        input="\n".join(assembly) + "\n", check=True, text=True, capture_output=True,
    )
    encodings = re.findall(r"encoding: \[([^\]]*)\]", obj.stdout)
    assert len(encodings) == len(assembly), obj.stdout
    contents = bytes(int(byte, 16) for line in encodings for byte in line.split(","))
    assert len(contents) % 4 == 0
    return " ".join(f"{int.from_bytes(contents[i:i + 4], 'little'):08x}"
                    for i in range(0, len(contents), 4))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llvm-mc", type=Path, required=True)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "vectors.tsv").open("w", newline="") as data, \
         (args.out / "programs.tsv").open("w", newline="") as programs:
        vectors = csv.writer(data, delimiter="\t", lineterminator="\n")
        shaders = csv.writer(programs, delimiter="\t", lineterminator="\n")
        vectors.writerow(["shape", "case", "a", "b", "c"])
        shaders.writerow(["shape", "words", "assembly"])
        for name, assembly, triples in shader_specs():
            shaders.writerow([name, words(assembly, args.llvm_mc), " | ".join(assembly)])
            for label, triple in triples:
                vectors.writerow([name, label, *(f"{v:08x}" for v in triple)])


if __name__ == "__main__":
    main()
