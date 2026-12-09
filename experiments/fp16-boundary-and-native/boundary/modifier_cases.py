#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate a deterministic modifier corpus with exact half outputs."""

import argparse
from pathlib import Path

from f16_oracle import _fused_units
from verify import exact_half

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--omod", type=int, choices=(1, 2, 3), required=True)
parser.add_argument("--clamp", action="store_true")
args = parser.parse_args()
exponent = (0, 1, 2, -1)[args.omod]

here = Path(__file__).resolve().parent
for line in (here / "fma-cases.txt").read_text().splitlines():
    if line.strip() and not line.startswith("#"):
        triple = tuple(int(x, 16) for x in line.split()[:3])
        units, special = _fused_units(*triple)
        matches = tuple(exact_half(units, special, exponent, mode)[args.clamp] for mode in ("rne", "rtz"))
        print(" ".join(f"{bits:04x}" for bits in (*triple, *matches)))
