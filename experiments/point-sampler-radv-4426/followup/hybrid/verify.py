#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the independent address oracle, readback digests and optional source archives."""

from argparse import ArgumentParser
from collections import Counter
import csv
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re
import subprocess

from analyze import CASES
from coordinate import LIMIT_BITS, addressed, bits, fixed_point_reference


ROOT = Path(__file__).resolve().parent
EVIDENCE = ROOT / "evidence"
BASE = "e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad"
PUBLISHED = "1dc42e523717596690a1a5430f0733b062cddb97"
FOLLOWUP = "experiments/point-sampler-radv-4426/followup"


def rows(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def check_address(adapter):
    baseline = EVIDENCE / f"{adapter}-address-signed.tsv"
    hybrid = EVIDENCE / f"{adapter}-address-hybrid.tsv"
    assert baseline.read_bytes() == hybrid.read_bytes(), adapter
    samples = rows(hybrid)
    columns = "mode dimension offset trunc listed u".split()
    keys = {tuple(row[field] for field in columns) for row in samples}
    assert len(samples) == len(keys) == 18360
    counted = Counter()
    for row in samples:
        u = int(row["u"], 16)
        if row["listed"] == "0" or row["trunc"] == "1":
            counted["gate controls"] += 1
        elif u & 0x7fffffff > LIMIT_BITS:
            counted["offset fallback"] += 1
        else:
            dimension = int(row["dimension"])
            cell = fixed_point_reference(u, dimension) + int(row["offset"])
            x = addressed(cell, dimension, row["mode"])
            expected = bits(0.0 if x < 0 else 65536.0 + x)
            assert int(row["word"], 16) == expected, (adapter, row, expected)
            counted["exact oracle"] += 1
    assert counted == {"gate controls": 13770, "offset fallback": 225, "exact oracle": 4365}
    print(f"{adapter}: 18,360 signed/hybrid address rows identical; 4,365 match the independent oracle")


@lru_cache
def expected_digest(taps, groups):
    digest = 0xcbf29ce484222325
    for lane in range(groups * 64):
        x, y = (lane & 63) + 1, ((lane >> 6) & 31) + 1
        for offset in range(1 if taps == 1 else 2):
            value = float(1 + (1 << 20) + (y + offset) * 256 + x + offset)
            digest = (digest ^ bits(value)) * 0x100000001b3 & 0xffffffffffffffff
    return f"{digest:016x}"


def check_timing_readbacks():
    counts = Counter()
    words = Counter()
    for row in rows(EVIDENCE / "readbacks.tsv"):
        adapter, phase = row["adapter"], row["phase"]
        case = tuple(int(row[field]) for field in ("width", "height", "taps", "groups"))
        _, _, taps, groups = case
        assert case in CASES
        expected_count = (1 if taps == 1 else 2) * groups * 64
        assert int(row["words_per_variant"]) == expected_count
        assert row["hash"] == expected_digest(taps, groups), row
        counts[adapter, phase, case] += 1
        words[adapter, phase] += 2 * expected_count
    assert counts == {(adapter, phase, case): total
                      for adapter in ("radeon", "nvidia")
                      for phase, total in (("check", 1), ("time", 2))
                      for case in CASES}
    for adapter in ("radeon", "nvidia"):
        assert words[adapter, "check"] == 3342336
        assert words[adapter, "time"] == 6684672
        print(f"{adapter}: all untimed and timed output digests match the signed-cell fixture")


def check_source(repo):
    git = ["git", "-C", str(repo)]
    archival = rows(EVIDENCE / "archives.tsv")
    assert {(r["commit"], r["path"]) for r in archival} == {(BASE, ""), (PUBLISHED, FOLLOWUP + "/timing")}
    for row in archival:
        commit, directory = row["commit"], row["path"]
        revision = f"{commit}:{directory}" if directory else f"{commit}^{{tree}}"
        tree = subprocess.check_output([*git, "rev-parse", revision], text=True).strip()
        assert tree == row["git_tree"], revision
        options = [directory] if directory else []
        archive = subprocess.check_output([*git, "archive", "--format=tar", commit, *options])
        assert sha256(archive).hexdigest() == row["archive_sha256"], revision
    for public, prior in (("coordinate.py", "portable/coordinate.py"), ("lower-helper.rs", "timing/lower-helper.rs")):
        expected = subprocess.check_output([*git, "show", f"{PUBLISHED}:{FOLLOWUP}/{prior}"])
        assert (ROOT / public).read_bytes() == expected, public
    original = subprocess.check_output([*git, "show", f"{PUBLISHED}:{FOLLOWUP}/timing/mip_timing.rs"], text=True)
    renamed = original.replace("biased", "signed").replace("center", "hybrid")
    assert (ROOT / "mip_timing.rs").read_text().rstrip("\n") == renamed.rstrip("\n")
    old = subprocess.check_output([*git, "show", f"{PUBLISHED}:{FOLLOWUP}/timing/prepare.py"], text=True)
    new = (ROOT / "prepare.py").read_text()
    segment = r"(?ms)^def assembly\(.*?(?=^def prepare\()"
    assert re.search(segment, old).group().strip() == re.search(segment, new).group().strip()
    print("Both Git source archives, the guest assembler and the timing fixture match their recorded provenance")


def check_emitted(capture):
    containers = rows(EVIDENCE / "emitted.tsv")
    keys = {(r["driver"], int(r["taps"]), r["role"]) for r in containers}
    assert len(containers) == len(keys) == 8
    assert keys == {(card, taps, role) for card in ("radeon", "nvidia")
                    for taps in (1, 4) for role in ("signed", "hybrid")}
    for row in containers:
        taps = int(row["taps"])
        stem = capture / row["driver"] / row["role"] / f"tap{taps}"
        dxil = stem.with_suffix(".dxil").read_bytes()
        assert len(dxil) == int(row["dxil_bytes"])
        assert sha256(dxil).hexdigest() == row["dxil_sha256"], stem
        assert sha256(stem.with_suffix(".bindings").read_bytes()).hexdigest() == row["bindings_sha256"], stem
        disassembly = stem.with_suffix(".dxil.txt").read_text()
        assert len(re.findall(r"call .*@dx\.op\.sampleLevel\.f32", disassembly)) == taps
        assert "Validation succeeded" in stem.with_suffix(".dxv.log").read_text()
    print("Eight independently emitted and validated DXIL containers match their recorded hashes and bindings")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--emitted", type=Path)
    args = parser.parse_args()
    for card in ("radeon", "nvidia"):
        check_address(card)
    check_timing_readbacks()
    if args.repo:
        check_source(args.repo)
    if args.emitted:
        check_emitted(args.emitted)
