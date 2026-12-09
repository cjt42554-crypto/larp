"""Build the finite-stream test against the two unmodified PR revisions."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

REVISIONS = {
    'pr-parent': '13e71fe84009bd3fe9a8832f9b9776dd4b3195c4',
    'pr-head': 'e902f10e05d751ccb3b4eb511627593b0133a6d7',
}

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('repo', type=Path)
parser.add_argument('out', type=Path)
args = parser.parse_args()
root = Path(__file__).resolve().parent
out = args.out.resolve()
out.mkdir(parents=True, exist_ok=True)
for name, revision in REVISIONS.items():
    target = out / name
    target.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=target) as tmp:
        snapshot = Path(tmp)
        archive = snapshot / 'source.tar'
        subprocess.run(['git', '-C', args.repo.resolve(), 'archive', '--format=tar', '-o', archive, revision], check=True)
        with tarfile.open(archive) as entries:
            entries.extractall(snapshot, filter='data')
        archive.unlink()
        subprocess.run([sys.executable, '-B', root / 'prepare_stream.py', snapshot, '--portable'], check=True)
        env = {**os.environ, 'CARGO_TARGET_DIR': str(target / 'target'), 'CARGO_BUILD_JOBS': '2'}
        result = subprocess.run([
            'cargo', 'test', '--release', '--locked', '--manifest-path', snapshot / 'tools/audio-tests/Cargo.toml',
            '--no-run', '--message-format=json',
        ], env=env, text=True, stdout=subprocess.PIPE, check=True)
        artifacts = map(json.loads, result.stdout.splitlines())
        binaries = [row['executable'] for row in artifacts if row.get('executable') and row['target']['name'] == 'larp_audio_tests']
        assert len(binaries) == 1
        shutil.copy2(binaries[0], target / 'dsp')
        print(name, revision, flush=True)
