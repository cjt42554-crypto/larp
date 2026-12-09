#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Write the fixed binary16 cases for the LarpCity GPU fixture."""

import itertools
from pathlib import Path
from random import Random

HERE = Path(__file__).resolve().parent
from f16_oracle import fma_bits, vector_sets


def main():
    sets = vector_sets(seed=4184)
    sampler = Random(4184)
    samples = (
        sets['issue'],
        sampler.sample(sets['specials'], 512),
        sampler.sample(sets['midpoint'], 768),
        sets['exact_product'],
        sampler.sample(sets['random_full'], 512),
        sampler.sample(sets['random_moderate'], 512),
    )
    cases = dict.fromkeys(itertools.chain.from_iterable(samples))
    with (HERE / 'fma-cases.txt').open('w', encoding='ascii') as fixture:
        fixture.write('# a b c rne rtz (binary16 hex)\n')
        for a, b, c in cases:
            rn = fma_bits(a, b, c)
            rz = fma_bits(a, b, c, rounding='rtz')
            fixture.write(f'{a:04x} {b:04x} {c:04x} {rn:04x} {rz:04x}\n')
    print(f'{len(cases)} unique vectors')


if __name__ == '__main__':
    main()
