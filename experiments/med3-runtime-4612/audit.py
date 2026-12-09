"""Verify recorded MED3 results, byte comparisons and CPU timing tables."""
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import median
import argparse
import base64
import csv
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
PATCH = 'f1b28bd9ba38fc9c5297191bca6068dfd190524dec96742dfa493f8de122f914'
REVISION = '7eeb875d98486c0b72f6d4e9672e6ebfa3fcf280'


def table(path):
    with path.open(newline='') as tsv:
        return list(csv.DictReader(tsv, delimiter='\t'))


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify_sources(repo):
    patch = base64.b64decode((ROOT / 'candidate.patch.b64').read_bytes())
    assert sha256(patch).hexdigest() == PATCH
    source = table(DATA / 'production-sources.tsv')
    assert len(source) == 5 and {record['commit'] for record in source} == {REVISION}
    if repo is not None:
        for record in source:
            contents = subprocess.check_output(['git', '-C', repo, 'show', f"{REVISION}:{record['path']}"])
            assert sha256(contents).hexdigest() == record['sha256'], record


def verify_readbacks():
    platforms = table(DATA / 'platforms.tsv')
    assert {r['pci'] for r in platforms} == {'1002:13c0', '10de:2d59'}
    assert all(r['flags'] == '0x0' for r in platforms)
    assert {r['readback_sha256'] for r in platforms} == {digest(DATA / 'readback.tsv')}
    assert (DATA / 'amd-translation.tsv').read_bytes() == (DATA / 'translation.tsv').read_bytes()
    assert len(table(DATA / 'nv-translation.tsv')) == 50
    subprocess.run([sys.executable, '-B', ROOT / 'fixtures' / 'score.py', DATA], check=True)


def verify_dxc(replay):
    static = {r['file']: r for r in table(DATA / 'static-comparison.tsv')}
    assert len(static) == 234 and all(r['same'] == '1' for r in static.values())
    validated = table(DATA / 'dxv.tsv')
    counts = Counter(r['adapter'] for r in validated)
    assert counts == {'static': 234, 'amd': 44, 'nv': 44, 'emit': 44}
    for r in validated:
        assert r['validation'] == 'pass'
        if r['adapter'] == 'static':
            assert r['sha256'] == static[r['shader']]['sha256'], r
    if replay is not None:
        paths = sorted(str(p.relative_to(replay)) for p in replay.rglob('*.dxil'))
        assert set(paths) == set(static)
        for name in paths:
            assert digest(replay / name) == static[name]['sha256'], name
    print('234 identical static containers and 366 successful DXV validations recorded.')


def display_pct(value):
    return f'{value:.5f}'


def key(record):
    return tuple(record[k] for k in ('host_profile', 'float_mask', 'case'))


def percentile(values, fraction):
    values = sorted(values)
    rank = fraction * (len(values) - 1)
    lower = int(rank)
    return values[lower] + (rank - lower) * (values[lower + 1] - values[lower])


def verify_timing(directory):
    pairs = defaultdict(list)
    for row in table(directory / 'pairs.tsv'):
        pairs[key(row)].append((row['first'], int(row['batch']), int(row['baseline_ns']), int(row['fixed_ns'])))
    for row in table(directory / 'summary.tsv'):
        samples = pairs.pop(key(row))
        assert len(samples) == 80 == int(row['pairs'])
        for i, (first, batch, before, after) in enumerate(samples):
            assert first == ('baseline' if i % 2 == 0 else 'fixed')
            assert batch == 192 == int(row['batch']) and before > 0 and after > 0
        paired = [(after / before - 1) * 100 for _, _, before, after in samples]
        assert row['paired_median_pct'] == display_pct(median(paired)), row
        assert row['paired_p10_pct'] == display_pct(percentile(paired, 0.10)), row
        assert row['paired_p90_pct'] == display_pct(percentile(paired, 0.90)), row
        assert row['baseline_median_us'] == f'{median(x[2] for x in samples) / batch / 1000:.6f}'
        assert row['fixed_median_us'] == f'{median(x[3] for x in samples) / batch / 1000:.6f}'
        assert int(row['byte_identical']) == (row['baseline_sha256'] == row['fixed_sha256']), row
    assert not pairs


def verify_graphics():
    def statuses(path):
        with path.open() as rows:
            result = {r[0]: r[1:] for r in csv.reader(rows, delimiter='\t')}
        assert len(result) == 56
        return result

    for width in (32, 64):
        baseline = statuses(DATA / 'graphics' / f'baseline-{width}.tsv')
        candidate = statuses(DATA / 'graphics' / f'candidate-{width}.tsv')
        supported = {case for case, row in baseline.items() if row[0] == 'ok'}
        added = {case for case, row in candidate.items() if row[0] == 'ok'} - supported
        assert len(supported) == 28 and len(added) == 15
        assert all(candidate[case][0] == 'ok' for case in supported)
        cases = ('defined-merge-finite-constant-med3-ps', 'whole-wave-finite-constant-med3-ps')
        for case in cases:
            assert baseline[case] == candidate[case], candidate[case]
    timing = table(ROOT / 'cpu' / 'graphics' / 'summary.tsv')
    fallbacks = [r for r in timing if r['case'] in cases]
    assert len(fallbacks) == 4 and all(r['byte_identical'] == '1' for r in fallbacks)
    print('Both host profiles retained all 28 previously accepted cases and added 15 translations.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, help='verify source fingerprints against local integrated commit')
    parser.add_argument('--static', type=Path, help='verify emitted static replay files against the recorded bytes')
    args = parser.parse_args()
    verify_sources(args.repo)
    verify_readbacks()
    verify_dxc(args.static)
    for label in ('main', 'aa', 'graphics'):
        verify_timing(ROOT / 'cpu' / label)
    verify_graphics()
    print('Verified the archived paired CPU timing and candidate fingerprint.')


if __name__ == '__main__':
    main()
