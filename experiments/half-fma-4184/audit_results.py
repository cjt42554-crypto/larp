#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Independently compare raw shader readbacks against arithmetic models."""
import argparse
import csv
from pathlib import Path
import struct
import sys

from f16_oracle import SIGN, f32_then_f16_bits, fma_bits, is_subnormal, matches


def flush(x):
    return x & SIGN if is_subnormal(x) else x


def split(a, b, c, mode):
    product = fma_bits(a, b, (a ^ b) & SIGN, mode)
    return fma_bits(product, 0x3c00, c, mode)


def audit(folder, cases):
    for wave in (32, 64):
        for tag, mode in (("rn", "rne"), ("rz", "rtz")):
            references = [
                (fma_bits(a,b,c,mode), f32_then_f16_bits(a,b,c,mode), split(a,b,c,mode),
                 flush(fma_bits(flush(a),flush(b),flush(c),mode))) for a,b,c in cases
            ]
            for instruction in ("fma", "fmac", "packed"):
                path = folder / f"wave{wave}-{tag}-{instruction}.bin"
                raw = path.read_bytes()
                if len(raw) != 4*len(cases):
                    raise ValueError(f"{path}: unexpected readback size")
                for lane in range(2 if instruction == "packed" else 1):
                    counts = [0]*4
                    for i, (word,) in enumerate(struct.iter_unpack("<I", raw)):
                        out = (word >> (16*lane)) & 0xffff
                        j = (i + lane*(len(cases)//2)) % len(cases)
                        for m, want in enumerate(references[j]):
                            counts[m] += not matches(want, out)
                    yield wave, mode, instruction, lane, len(cases), *counts


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cases", type=Path)
    p.add_argument("directories", type=Path, nargs="+")
    args = p.parse_args()
    cases = [tuple(int(x,16) for x in line.split()[:3]) for line in args.cases.read_text().splitlines()
             if line and not line.startswith("#")]
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("variant", "device", "guest_wave", "mode", "instruction", "lane", "cases",
                     "exact_mismatches", "f32_first_mismatches", "split_half_mismatches", "flushed_fused_mismatches"))
    for folder in args.directories:
        for row in audit(folder, cases):
            writer.writerow((folder.parent.name, folder.name.removesuffix("-check"), *row))


if __name__ == "__main__":
    main()
