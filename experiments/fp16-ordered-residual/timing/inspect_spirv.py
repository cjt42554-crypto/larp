#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Match VKD3D's diagnostic SPIR-V to the timed DXIL and count operations."""

import argparse
import csv
from pathlib import Path
import re
import subprocess


OPS = [
    ("fma", r"OpExtInst .* Fma "),
    ("fmul", r"OpFMul "),
    ("fadd", r"OpFAdd "),
    ("fsub", r"OpFSub "),
    ("fabs", r"OpExtInst .* FAbs "),
    ("ord_lt", r"OpFOrdLessThan "),
    ("select", r"OpSelect "),
]


def inspect(args, adapter, host, dump):
    dumped = {path.read_bytes(): path for path in dump.glob("*.dxil")}
    for variant, name in (("two-sum", "reference"), ("ordered", "ordered")):
        for shape in ("dependent", "independent"):
            source = args.emissions / variant / host / f"{shape}.dxil"
            found = dumped[source.read_bytes()]
            asm = subprocess.check_output([args.spirv_dis, found.with_suffix(".spv")], text=True)
            if variant == "ordered":
                subs = set(re.findall(r"^\s*(%\S+) = OpFSub ", asm, re.M))
                decorated = set(re.findall(r"^\s*OpDecorate (%\S+) NoContraction\s*$", asm, re.M))
                assert len(subs) == 128 and subs <= decorated, source
            counts = [len(re.findall(pattern, asm)) for _, pattern in OPS]
            yield [adapter, name, shape, found.stem, *counts]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("emissions", type=Path)
    parser.add_argument("--radeon-dump", type=Path, required=True)
    parser.add_argument("--nvidia-dump", type=Path, required=True)
    parser.add_argument("--spirv-dis", default="spirv-dis")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with args.output.open("w", newline="", encoding="utf-8") as handle:
        output = csv.writer(handle, delimiter="\t", lineterminator="\n")
        output.writerow(["adapter", "revision", "shape", "vkd3d_id", *(name for name, _ in OPS)])
        output.writerows(inspect(args, "radeon", "amd", args.radeon_dump))
        output.writerows(inspect(args, "nvidia", "nvidia", args.nvidia_dump))


if __name__ == "__main__":
    main()
