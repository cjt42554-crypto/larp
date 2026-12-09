"""Check raw finite/signaling-NaN arithmetic and same-dispatch MODE.IEEE reads."""
import argparse
from collections import Counter
import csv
from pathlib import Path
import struct

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('capture', type=Path)
options = parser.parse_args()
source = options.capture

def read(path):
    with path.open(encoding='ascii', newline='') as table:
        return list(csv.DictReader(table, delimiter='\t'))

expected_failures = {'initial-read', 'unknown-merge-both', 'unrelated-read'}
controls = {0, 1, 2, 3, 0x80000000, 0x80000001}
nan_words = {0x7f812345, 0xff823456}
positions = {'first': 0, 'middle': 1, 'last': 2}
translated = read(source / 'translation.tsv')
assert len(translated) == 50
for record in translated:
    shape = record['shape']
    detail = record['details']
    if shape in expected_failures:
        assert record['translation'] == 'failed', record
        assert ('initial HW_REG_MODE.IEEE' if shape != 'unrelated-read' else 's_getreg_b32') in detail, record
    else:
        assert record['translation'] == 'ok', record

counts = Counter()
wrong = Counter()
seen = set()
mode_rows = 0
for row in read(source / 'readback.tsv'):
    wave = int(row['guest_wave'])
    shape = row['shape']
    case = row['position']
    control = int(row['sgpr_input'], 16)
    nan = int(row['nan'], 16)
    assert wave in (32, 64) and control in controls, row
    assert int(row['sgpr_low_bit']) == control & 1, row
    operands = [0xbf800000, 0x3f800000, 0x40000000]
    if case == 'finite':
        assert nan == 0, row
    else:
        assert case in positions and nan in nan_words, row
        operands[positions[case]] = nan
    assert operands == [int(row[k], 16) for k in ('a', 'b', 'c')], row
    expected_mode = control & 1
    if shape in ('untouched', 'literal-off', 'exec-empty-both'):
        expected_mode = 0
    elif shape in ('literal-on', 'exec-readback-both'):
        expected_mode = 1
    elif shape == 'range-both':
        expected_mode = (control >> 1) & 1
    word = int(row['word'], 16)
    lane = int(row['lane'])
    key = (wave, shape, case, nan, control, lane)
    assert key not in seen and 0 <= lane < wave, key
    seen.add(key)
    if shape == 'root-echo':
        expected = control ^ lane
    elif shape == 'sgpr-read':
        expected = expected_mode
    elif case == 'finite':
        expected = 0x3f800000
    elif expected_mode == 0:
        expected = 0x3f800000 if case == 'first' else 0xbf800000
    elif case == 'last':
        expected = nan | 0x00400000
    else:
        expected = 0x40000000
    if shape == 'omod-both' and expected_mode == 0:
        expected = struct.unpack('<I', struct.pack('<f', 2.0 * struct.unpack('<f', struct.pack('<I', expected))[0]))[0]
    if word != expected:
        wrong[wave, shape] += 1
        if wrong[wave, shape] <= 2:
            print('expression', key, f'{word:08x}', f'{expected:08x}')
    if shape.endswith('-both'):
        assert row['mode_read'] != '-', key
        mode = int(row['mode_read'], 16)
        if mode != expected_mode:
            wrong[wave, shape] += 1
            if wrong[wave, shape] <= 2:
                print('mode', key, mode, expected_mode)
        mode_rows += 1
    else:
        assert row['mode_read'] == '-', key
    counts[wave, shape] += 1

for row in translated:
    wave = int(row['guest_wave'])
    shape = row['shape']
    assert counts[wave, shape] == (42 * wave if row['translation'] == 'ok' else 0), (row, counts[wave, shape])
assert not wrong, wrong
print(f'{sum(counts.values()):,} arithmetic or echo readbacks and {mode_rows:,} paired MODE.IEEE readbacks matched using both guest widths.')
