#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure constant endpoint operand words through both native wave widths."""

import argparse
from pathlib import Path
import sys

from inputs import GUEST, HERE, rows

NATIVE = HERE / "native"
sys.path.insert(0, str(NATIVE if NATIVE.is_dir() else GUEST))
from hip_readback import driver


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--build", type=Path, default=HERE / "native-nine-build" if NATIVE.is_dir()
                      else GUEST / "build-explicit")
    args.add_argument("--output", type=Path, default=HERE / "inputs/native-endpoints.tsv")
    opts = args.parse_args()
    cases = [(f"{r['shape']}.{r['case']}", tuple(int(r[k], 16) for k in "abc"))
             for r in rows(HERE / "inputs/endpoint-inputs.tsv")]
    presets = [f"w{w}-i{i}-x0-d0-set{i}" for w in (32, 64) for i in (0, 1)]
    driver(opts.build, opts.output, 0, presets, probe_cases=cases)


if __name__ == "__main__":
    main()
