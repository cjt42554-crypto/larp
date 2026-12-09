#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Rebuild the paired summary, optionally collecting fresh raw captures."""

import argparse
import csv
from hashlib import sha256
from itertools import groupby
from pathlib import Path
import re
import statistics
import struct
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'fixtures'))
from kernels import LANE_CASES, ROOTS, SHAPES, expected


PROFILES = tuple(ROOTS)
IDENTITIES = {'radeon': ('1002:13c0', 64), 'nvidia': ('10de:2d59', 32)}
TICK_COLUMNS = ('run', 'shape', 'profile', 'round', 'order', 'frequency', 'upstream_ticks', 'structured_ticks')


def write_tsv(path, fields, rows):
    with path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(fields)
        writer.writerows(rows)


def read_tsv(path):
    with path.open(encoding='utf-8') as stream:
        return list(csv.DictReader(stream, delimiter='\t'))


def oracle(shape, profile, structured, lanes):
    assert lanes % LANE_CASES == 0
    words = bytearray()
    for lane in range(LANE_CASES):
        words.extend(struct.pack('<4I', *expected(shape, profile, structured, lane)))
    return words * (lanes // LANE_CASES)


def collect(source, output):
    ticks = []
    words = []
    devices = []
    for adapter, (pci, wave) in IDENTITIES.items():
        for start in (0, 1):
            run_name = f'{adapter}-{start}'
            folder = source / run_name
            console = (folder / 'console.log').read_text(encoding='utf-8')
            found = re.search(r'^DEVICE (\S+) flags=0x0 wave_min=(\d+) wave_max=(\d+)$', console, re.M)
            assert found and found[1] == pci and int(found[3]) == wave, run_name
            assert 'test result: ok. 1 passed; 0 failed' in console, run_name
            devices.append((run_name, *found.groups()))
            for shape in SHAPES:
                for profile in PROFILES:
                    case = f'{shape}-{profile}'
                    result = re.search(rf'^RESULT {case} frequency=(\d+) verified_lanes_per_variant=(\d+)$', console, re.M)
                    assert result and int(result[2]) == 65_536, (run_name, case)
                    frequency, lanes = map(int, result.groups())
                    for row in read_tsv(folder / f'{case}.tsv'):
                        ticks.append((run_name, shape, profile, row['round'], row['order'], frequency,
                                      row['base_ticks'], row['patch_ticks']))
                    compared = []
                    for filename, side in [('base', 'upstream'), ('candidate', 'structured')]:
                        want = oracle(shape, profile, filename == 'candidate', lanes)
                        got = (folder / f'{case}.{filename}.bin').read_bytes()
                        assert got == want, (run_name, case, side)
                        actual_hash = sha256(got).hexdigest()
                        words.append((run_name, shape, profile, side, len(got)//4,
                                      actual_hash, sha256(want).hexdigest()))
                        compared.append(actual_hash)
                    assert (compared[0] == compared[1]) == (profile == 'finite'), (run_name, case)

    assert len(ticks) == 768 and sum(row[4] for row in words) == 8_388_608
    output.mkdir(parents=True, exist_ok=True)
    write_tsv(output / 'raw-pairs.tsv', TICK_COLUMNS, sorted(ticks, key=lambda r: (*r[:3], int(r[3]))))
    write_tsv(output / 'oracle-readback.tsv', ('run', 'shape', 'profile', 'side', 'words', 'raw_sha256', 'oracle_sha256'),
              sorted(words))
    write_tsv(output / 'devices.tsv', ('run', 'pci', 'wave_min', 'wave_max'), sorted(devices))


def summarize(output):
    rows = read_tsv(output / 'raw-pairs.tsv')
    key = lambda row: (row['run'], row['shape'], row['profile'])
    result = []
    for group, group_rows in groupby(sorted(rows, key=key), key):
        paired = list(group_rows)
        assert len(paired) == 48
        assert sorted(int(r['round']) for r in paired) == list(range(48))
        assert sorted(r['order'] for r in paired) == ['AB']*24 + ['BA']*24
        frequencies = {int(r['frequency']) for r in paired}
        assert len(frequencies) == 1
        frequency = frequencies.pop()
        a, b = ([int(row[name]) for row in paired] for name in ('upstream_ticks', 'structured_ticks'))
        assert min(a) > 0 and min(b) > 0
        ratios = [(right/left - 1)*100 for left, right in zip(a, b)]
        p = statistics.quantiles(ratios, n=10, method='inclusive')
        med_a, med_b = (statistics.median(ticks)*10**6 / frequency for ticks in (a, b))
        metrics = (med_a, med_b, statistics.median(ratios), p[0], p[-1])
        result.append((*group, *(f'{x:.3f}' for x in metrics)))
    assert len(result) == 16
    print('run\tshape\tprofile\tupstream_us\tstructured_us\tmedian_delta_pct\tp10_delta_pct\tp90_delta_pct')
    for row in result:
        print(*row, sep='\t')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', type=Path, help='directory of raw run directories and readbacks')
    parser.add_argument('--results', type=Path, default=HERE / 'results')
    args = parser.parse_args()
    if args.capture:
        collect(args.capture.resolve(), args.results.resolve())
    summarize(args.results)
