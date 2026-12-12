#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the full 4-by-2-by-2 matrix and which DXIL the real loader selected."""

import argparse
import csv
from itertools import product
from pathlib import Path

FORMULA = '0aa7934094794dbf'
WATER = ('6871d6e4b3ac9a10', '926c46bab3b86bd6')


def verify(path):
    with path.open() as f:
        rows = list(csv.DictReader(f, delimiter='\t'))
    table = {(r['package'], r['wide'], r['configured_nvidia'], r['shader']): r for r in rows}
    packages = ('full', 'no-sidecars', '349-sidecar', 'formula-on', 'formula-off', 'off')
    flags = ('false', 'true')
    assert len(rows) == len(table) == 72
    expected = set(product(packages, flags, flags, (FORMULA, *WATER)))
    assert set(table) == expected
    for mode, wide, vendor, shader in sorted(expected):
        row = table[mode, wide, vendor, shader]
        assert row['applied'] in flags and row['sidecar'] in flags
        has_sidecar = shader in WATER and (mode in ('full', 'formula-on', 'formula-off') or (mode == '349-sidecar' and shader == WATER[1]))
        selected = has_sidecar or (shader == FORMULA and mode not in ('off', 'formula-off'))
        assert (row['sidecar'] == 'true') == has_sidecar
        assert (row['applied'] == 'true') == selected
        assert int(row['samplers']) == (6 if has_sidecar else 0)
        digest = row['selected_blake3']
        assert digest == table[mode, wide, 'false', shader]['selected_blake3']
        if selected:
            assert len(bytes.fromhex(digest)) == 32
            assert digest == table['full', wide, 'false', shader]['selected_blake3']
            assert digest != table['full', 'true' if wide == 'false' else 'false', 'false', shader]['selected_blake3']
        elif shader == FORMULA:
            assert digest == table['off', 'false', 'false', FORMULA]['selected_blake3']
            assert digest != table['full', wide, vendor, shader]['selected_blake3']
        else:
            assert digest == '-'
    print('72 loader results verified across six packages, two descriptor heaps and two configured host identities.')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('table', type=Path)
    verify(cli.parse_args().table)
