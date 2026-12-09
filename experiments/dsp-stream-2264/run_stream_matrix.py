"""Replay exact Larp upstream DSP revisions on one CPU and optional QEMU CPU modes."""
import argparse
import csv
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys

here = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('repo', type=Path)
parser.add_argument('output', type=Path)
parser.add_argument('--qemu', type=Path, help='QEMU x86-64 user-mode executable')
parser.add_argument('--built', action='store_true', help='reuse the binaries built in output')
args = parser.parse_args()
out = args.output.resolve()
if not args.built:
    subprocess.run([sys.executable, '-B', here / 'build_exact.py', args.repo, out], check=True)
models = [('native', [])]
if args.qemu:
    models.extend([('noavx2', [args.qemu, '-cpu', 'max,avx2=off,fma=on']),
                   ('nofma', [args.qemu, '-cpu', 'max,avx2=on,fma=off']),
                   ('both', [args.qemu, '-cpu', 'max,avx2=on,fma=on'])])
pattern = re.compile(r'DSP_STREAM partitions=(\d+) blocks=(\d+) samples=(\d+) peak=(\S+) max=(\S+) rms=(\S+)')
stream = []
comparison = []
pairs = ('pr-parent', 'pr-head')
for profile, emulator in models:
    feature_sets = []
    for revision in pairs:
        folder = out / revision / profile
        folder.mkdir(exist_ok=True)
        result = subprocess.run([*emulator, out / revision / 'dsp', '--exact',
                                'dsp::stream_reference::valid_dsp_stream_matches_direct_f64_reference',
                                '--nocapture', '--test-threads=1'], check=True, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, env={**os.environ, 'DSP_STREAM_CAPTURE': str(folder), 'LARP_DSP_REVERB': '1'})
        (folder / 'run.log').write_text(result.stdout)
        settings = re.search(r'DSP CPU avx2=(true|false) fma=(true|false)', result.stdout)
        assert settings and len(pattern.findall(result.stdout)) == 3
        feature_sets.append(settings.groups())
        for partitions, blocks, samples, peak, error, rms in pattern.findall(result.stdout):
            data = (folder / (partitions + '.f32le')).read_bytes()
            assert len(data) == int(samples) * 4
            stream.append([profile, revision, *settings.groups(), partitions, blocks, samples, peak, error, rms, hashlib.sha256(data).hexdigest()])
    assert feature_sets[0] == feature_sets[1]
    expected_features = {'noavx2':('false','true'), 'nofma':('true','false'), 'both':('true','true')}
    if profile in expected_features:
        assert feature_sets[0] == expected_features[profile]
    cross = subprocess.check_output([sys.executable, '-B', here / 'compare_pcm.py', out / pairs[0] / profile, out / pairs[1] / profile], text=True)
    for row in list(csv.DictReader(cross.splitlines(), delimiter='\t')):
        if profile in ('noavx2', 'nofma'):
            assert int(row['different_words']) == 0
        comparison.append([profile, *row.values()])

def save(name, headers, rows):
    with (out / name).open('w', newline='') as file:
        writer = csv.writer(file, delimiter='\t', lineterminator='\n')
        writer.writerow(headers)
        writer.writerows(rows)
save('streams.tsv', ('profile','revision','avx2','fma','partitions','blocks','samples','reference_peak','max_reference_error','rms_reference_error','pcm_sha256'), stream)
save('comparisons.tsv', ('profile','partitions','samples','different_words','maximum_abs_delta','rms_delta','baseline_sha256','candidate_sha256'), comparison)
print(f'{len(stream)} streams and {len(comparison)} revision comparisons verified.')
