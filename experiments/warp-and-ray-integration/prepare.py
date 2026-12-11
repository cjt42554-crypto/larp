#!/usr/bin/env python3
"""Recreate all four measured trees and the two readback test overlays."""

import argparse
import csv
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

package = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("repository", type=Path, help="Larp clone containing the three pinned commits")
parser.add_argument("output", type=Path, help="new directory for checkouts and builds")
args = parser.parse_args()
repository = args.repository.resolve()
output = args.output.resolve()

with (package / "data/trees.tsv").open() as file:
    roles = {row["role"]: row for row in csv.DictReader(file, delimiter="\t")}

def git(*argv):
    return subprocess.check_output(["git", "-C", str(repository), *argv], text=True).strip()

base, warp, ray = (roles["combined"][key] for key in ("main", "pr_4524", "pr_4550"))
warp_tree = git("merge-tree", "--write-tree", base, warp)
temporary_parent = git(
    "-c", "user.name=Larp Replay", "-c", "user.email=replay@example.invalid",
    "commit-tree", warp_tree, "-p", base, "-p", warp, "-m", "Local WARP regression replay",
)
trees = {
    "main": git("rev-parse", base + "^{tree}"),
    "warp": warp_tree,
    "ray": git("merge-tree", "--write-tree", base, ray),
    "combined": git("merge-tree", "--write-tree", temporary_parent, ray),
}
assert all(trees[role] == row["tree"] for role, row in roles.items())
output.mkdir(parents=True)
for role, tree in trees.items():
    target = output / f"source-{role}"
    target.mkdir()
    with subprocess.Popen(["git", "-C", str(repository), "archive", tree], stdout=subprocess.PIPE) as job:
        assert job.stdout is not None
        with tarfile.open(fileobj=job.stdout, mode="r|") as source:
            source.extractall(target, filter="data")
        assert job.wait() == 0
    print(role, tree)

path = Path("crates/larp-shader/src/emit/rayquery.rs")
boundary = b"#[cfg(test)]\nmod tests {"
fixture = (output / "source-combined" / path).read_bytes().split(boundary, 1)[1]
# Verify the hardware adapter here. The native WARP result has a separate workflow.
old_adapters = b'[("hardware", false), ("warp", true)]'
old_warp = b"let adapter = Host::warp_adapter(&factory)?;"
assert fixture.count(old_adapters) == fixture.count(old_warp) == 1
fixture = fixture.replace(old_adapters, b'[("hardware", false)]').replace(
    old_warp, b"let adapter: IDXGIAdapter1 = factory.EnumWarpAdapter().map_err(err)?;",
)
with (package / "data/matrix-source.tsv").open() as file:
    hashes = {row["role"]: row for row in csv.DictReader(file, delimiter="\t")}
for role in ("main", "combined"):
    source = output / f"source-matrix-{role}"
    shutil.copytree(output / f"source-{role}", source)
    destination = source / path
    production = destination.read_bytes().split(boundary, 1)[0]
    destination.write_bytes(production + boundary + fixture)
    subprocess.run([sys.executable, str(package / "instrument-ray-test.py"), str(source)], check=True)
    original, tests = destination.read_bytes().split(boundary, 1)
    assert production == original
    assert hashlib.sha256(production).hexdigest() == hashes[role]["production_sha256"]
    assert hashlib.sha256(tests).hexdigest() == hashes[role]["test_fixture_sha256"]
    print(f"matrix-{role} production and test overlay fingerprints match")
