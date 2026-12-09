#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate every packed word written by the synthetic DXIL timing dispatch."""
import argparse
from functools import lru_cache
from pathlib import Path
import struct

from f16_oracle import f32_then_f16_bits, fma_bits


@lru_cache(maxsize=None)
def expected(mask, independent, fused):
    a = 0x28002400 | mask
    b = 0xbd003c00
    c = 0xbc003c00 | mask
    accum = [c ^ (j * 0x00100010) for j in range(4)]
    reference = fma_bits if fused else f32_then_f16_bits
    for i in range(32):
        j = i % 4 if independent else 0
        lo = reference(a & 0xffff, b & 0xffff, accum[j] & 0xffff)
        hi = reference(a >> 16, b >> 16, accum[j] >> 16)
        accum[j] = lo | hi << 16
    return tuple(accum)


def check(path, fused):
    independent = "independent" in path.stem
    data = path.read_bytes()
    count = 512 * 64
    assert len(data) == count * 16, f"unexpected timing output size in {path}"
    for tid, words in enumerate(struct.iter_unpack("<4I", data)):
        want = expected(tid & 0x00070007, independent, fused)
        if words != want:
            raise ValueError(f"{path.name} thread {tid}: saw {words}, expected {want}")
    print(f"{path.name}: {count:,} four-word outputs matched")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="+")
    parser.add_argument("--f32-first", action="store_true")
    args = parser.parse_args()
    for path in args.path:
        check(path, not args.f32_first)
