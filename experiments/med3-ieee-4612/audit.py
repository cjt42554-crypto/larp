"""Verify the complete source and text bundle for Larp's IEEE MED3 experiment."""

import base64
from collections import Counter
import csv
from hashlib import sha256
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
PATCH = "1e45a3b34b82e3680106d7c8bc2fc04803256fbbfe43442d1dfc4c6e2e292b9e"


def verify_manifest(manifest):
    files = set()
    for row in manifest.read_text().splitlines():
        digest, name = row.split("  ", 1)
        path = manifest.parent / name
        assert path.is_file() and not path.is_symlink() and path not in files, name
        files.add(path)
        assert sha256(path.read_bytes()).hexdigest() == digest, name
    return files


def compare_committed_to_frozen():
    base = ROOT / "physical/results/containers.tsv"
    candidate = ROOT / "committed-emission"
    assert base.read_bytes() == (candidate / "frozen-signatures.tsv").read_bytes()
    common = ("device", "mask", "guest_wave", "shape", "mode")
    with base.open(newline="") as containers, (candidate / "comparison.tsv").open(newline="") as comparison:
        frozen = {
            tuple(row[column] for column in common): row
            for row in csv.DictReader(containers, delimiter="\t")
        }
        assert len(frozen) == 234
        unique, waves = set(), Counter()
        for row in csv.DictReader(comparison, delimiter="\t"):
            control = frozen.pop(tuple(row[column] for column in common))
            assert row["commit_sha256"] == row["frozen_sha256"] == control["candidate_sha256"]
            assert row["commit_bytes"] == row["frozen_bytes"] == control["candidate_bytes"]
            assert row["byte_compare"] == "yes" and row["dxv"] == "pass"
            unique.add(row["commit_sha256"])
            waves[row["guest_wave"]] += 1
        assert len(unique) == 29 and not frozen and waves == {"32": 117, "64": 117}
    print("Exact candidate: 234 matching physical-matrix DXIL signatures, 29 unique", flush=True)


def main():
    manifest = ROOT / "SHA256SUMS"
    files = verify_manifest(manifest)
    assert files == {p for p in ROOT.rglob("*") if p.is_file() and p != manifest}
    print(f"Verified SHA-256 for {len(files)} source and text files", flush=True)
    for manifest in (ROOT / "compile-cost/SHA256SUMS", ROOT / "committed-emission/SHA256SUMS"):
        verify_manifest(manifest)
    patches = [
        base64.b64decode(path.read_bytes())
        for path in (ROOT / "physical/with-omod.patch.b64", ROOT / "compile-cost/frozen.patch.b64")
    ]
    assert patches[0] == patches[1] and sha256(patches[0]).hexdigest() == PATCH
    compare_committed_to_frozen()
    for script in (
        "physical/verify_saved.py",
        "native-warp/audit_warp.py",
        "compile-cost/audit.py",
        "gpu-timing/audit.py",
    ):
        subprocess.run([sys.executable, "-B", ROOT / script], check=True)


if __name__ == "__main__":
    main()
