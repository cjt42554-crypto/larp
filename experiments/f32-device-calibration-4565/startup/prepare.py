"""Prepare a fresh checked source tree for the exact smoke or timing experiment."""

import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parent
REVISIONS = {
    "host": "2d024bc6e2d0391e7f0c959b6b25b77eeec68d92",
    "timing": "0f8ee0a1dc7eb77f44d06e1cacd9aa663c3fa449",
}

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("mode", choices=REVISIONS)
parser.add_argument("repository", type=Path)
parser.add_argument("source_tree", type=Path)
args = parser.parse_args()
commit = REVISIONS[args.mode]
repo = args.repository.resolve()
source = args.source_tree.resolve()
source.mkdir()

with subprocess.Popen(["git", "-C", str(repo), "archive", commit], stdout=subprocess.PIPE) as proc:
    with tarfile.open(fileobj=proc.stdout, mode="r|") as archive:
        archive.extractall(source, filter="data")
    if proc.wait():
        raise RuntimeError(f"cannot archive {commit}")

host = source / "crates/larp-gpu/src/host.rs"
if args.mode == "host":
    hashes = ROOT / "results/source-hashes.tsv"
    for row in hashes.read_text().splitlines()[1:]:
        revision, path, digest = row.split("\t")
        assert revision == commit
        if path == "appended scratch test":
            contents = (ROOT / "host-smoke.rs").read_bytes()
        else:
            contents = (source / path).read_bytes()
        assert sha256(contents).hexdigest() == digest, path
    host.write_bytes(host.read_bytes() + (ROOT / "host-smoke.rs").read_bytes())
else:
    patch = ROOT / "prototype/emitter.patch"
    subprocess.run(["git", "apply", str(patch)], check=True, cwd=source)
    module = host.parent / "host/fma_calibration.rs"
    shutil.copyfile(ROOT / "prototype/fma_calibration.rs", module)
    with host.open("a", encoding="utf-8") as file:
        print("\n#[cfg(test)]\nmod fma_calibration;", file=file)
print(commit)
