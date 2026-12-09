#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare the Python oracles and two round-to-odd sequences to SoftFloat."""

import argparse
from array import array
from pathlib import Path
from random import Random
import subprocess

from f16_oracle import f32_then_f16_bits, fma_bits, matches, vector_sets


def check(triples, checker):
    input_bytes = array('H', (bits for triple in triples for bits in triple)).tobytes()
    output = subprocess.run([checker], input=input_bytes, capture_output=True, check=True).stdout
    results = array('H')
    results.frombytes(output)
    if len(results) != len(triples) * 8:
        raise RuntimeError(f'validator returned {len(results)} words for {len(triples)} inputs')

    baseline_diffs = []
    for index, rounding in enumerate(('rne', 'rtz')):
        baseline_diff = 0
        for offset, triple in enumerate(triples):
            start = offset * 8 + index * 4
            direct, baseline, standard, parallel = results[start:start + 4]
            exact = fma_bits(*triple, rounding)
            expected_baseline = f32_then_f16_bits(*triple, rounding)
            expected_values = (exact, expected_baseline, exact, exact)
            for label, expected, got in zip(
                ('single round', 'double round', 'standard odd', 'parallel odd'),
                expected_values,
                (direct, baseline, standard, parallel),
            ):
                if not matches(expected, got):
                    operands = ' '.join(f'{bits:#06x}' for bits in triple)
                    raise AssertionError(
                        f'{label} {rounding} {operands} expected {expected:#06x}, got {got:#06x}'
                    )
            if not matches(exact, baseline):
                baseline_diff += 1
        baseline_diffs.append(baseline_diff)
    return baseline_diffs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checker', type=Path)
    parser.add_argument('--extra', type=int, default=0, help='additional full-range seeded triples')
    args = parser.parse_args()
    checker = args.checker.resolve()
    cases = vector_sets()
    if args.extra:
        rng = Random(754)
        cases['extra_full'] = [
            (rng.getrandbits(16), rng.getrandbits(16), rng.getrandbits(16))
            for _ in range(args.extra)
        ]
    total = 0
    for name, triples in cases.items():
        rne, rtz = check(triples, checker)
        print(f'{name:16s} {len(triples):9d} inputs  baseline differs RNE {rne:6d} / RTZ {rtz:6d}')
        total += len(triples)
    print('Both corrected forms and both Python oracles matched the SoftFloat references.')
    print(f'{total} inputs, two rounding modes.')


if __name__ == '__main__':
    main()
