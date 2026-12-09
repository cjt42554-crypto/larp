#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Record instruction families in the emitted DXIL and compare guest wave sizes."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess


def describe(shader, dxc):
    ir = subprocess.run([str(dxc), "-dumpbin", str(shader)], capture_output=True, text=True, check=True).stdout
    instructions = Counter()
    in_func = False
    for line in ir.splitlines():
        if line.startswith("define "):
            in_func = True
        elif line == "}":
            in_func = False
        elif in_func:
            match = re.match(r"\s*%[-.\w]+\s*=\s*(\w+)\s+", line)
            if not match:
                continue
            op = match.group(1)
            if op == "call":
                intrinsic = re.search(r"@(dx\.op\.[^(]+)\(i32 (\d+)", line)
                if intrinsic:
                    op = ".".join(intrinsic.groups())
            instructions[op] += 1
    data = shader.read_bytes()
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "instructions": dict(sorted(instructions.items()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="+", help="directories containing timing DXIL")
    parser.add_argument("--dxc", required=True, type=Path)
    args = parser.parse_args()
    results = {}
    for d in args.directory:
        files = sorted(d.glob("wave*-dependent.dxil")) + sorted(d.glob("wave*-independent.dxil"))
        if len(files) != 4:
            raise ValueError(f"Missing a timing shader in {d}")
        key = f"{d.parent.name}/{d.name}"
        results[key] = {p.stem: describe(p, args.dxc) for p in files}
    print(json.dumps(results, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
