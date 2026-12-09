#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Regenerate the fixed binary16 input and expected-result words."""

from itertools import chain
from random import Random

from f16_oracle import fma_bits, vector_sets


def main():
    sets = vector_sets(seed=4184)
    sampler = Random(4184)
    subsets = (
        sets["issue"],
        sampler.sample(sets["specials"], 512),
        sampler.sample(sets["midpoint"], 768),
        sets["exact_product"],
        sampler.sample(sets["random_full"], 512),
        sampler.sample(sets["random_moderate"], 512),
    )
    print("# a b c rne rtz (binary16 hex)")
    for a, b, c in dict.fromkeys(chain.from_iterable(subsets)):
        rn = fma_bits(a, b, c)
        rz = fma_bits(a, b, c, rounding="rtz")
        print(f"{a:04x} {b:04x} {c:04x} {rn:04x} {rz:04x}")


if __name__ == "__main__":
    main()
