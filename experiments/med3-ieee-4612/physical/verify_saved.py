#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate the archived evidence and reproduce its arithmetic tables offline."""

import base64
from collections import Counter
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root / "candidate"))
import measure


for line in (root / "SHA256SUMS").read_text().splitlines():
    expected, name = line.split("  ", 1)
    actual = hashlib.sha256((root / name).read_bytes()).hexdigest()
    assert actual == expected, name

patch = base64.b64decode((root / "with-omod.patch.b64").read_bytes())
assert hashlib.sha256(patch).hexdigest() == "1e45a3b34b82e3680106d7c8bc2fc04803256fbbfe43442d1dfc4c6e2e292b9e"
expanded = list(measure.tsv(root / "gzip-provenance.tsv"))
assert len(expanded) == 13
for row in expanded:
    raw = (root / row["raw_tsv"]).read_bytes()
    assert len(raw) == int(row["raw_bytes"]) and hashlib.sha256(raw).hexdigest() == row["raw_sha256"]

with tempfile.TemporaryDirectory(prefix="med3-readbacks-") as output:
    results = Path(output)
    subprocess.run([
        sys.executable, "-B", root / "candidate/measure.py",
        "--base", root / "data/base",
        "--candidate", root / "data/final",
        "--native", root / "data/native",
        "--dynamic-reference", root / "data/hip.tsv",
        "--output", results,
    ], check=True)
    for name in ("readback-summary.tsv", "ieee-on-mismatches.tsv"):
        expected = root / "results" / name
        assert expected.read_bytes() == (results / name).read_bytes(), name

aggregates = {}
for row in measure.tsv(root / "results/readback-summary.tsv"):
    config = (row["device"], int(row["mask"]))
    aggregate = aggregates.setdefault(config, Counter())
    if row["mode"] == "on":
        aggregate["old"] += int(row["base_exact"])
        aggregate["new"] += int(row["candidate_exact"])
        aggregate["total"] += int(row["rows"])
    else:
        assert row["old_equal_new"] == row["rows"]
        aggregate["unchanged"] += int(row["rows"])
for key, expected in {
    ("amd", 0): (996, 1238, 1256, 2512),
    ("nv", 0): (932, 1246, 1256, 2512),
    ("nv", 4): (932, 1246, 1256, 2512),
}.items():
    values = tuple(aggregates[key][k] for k in ("old", "new", "total", "unchanged"))
    assert values == expected
    print(f"{key}: explicit IEEE {values[0]} -> {values[1]}/{values[2]}, other modes {values[3]} identical")

native = measure.read_native(root / "data/native", root / "data/hip.tsv")
observed = {
    (revision, device, mask): measure.read_device(
        root / f"data/{revision}/{device}-{mask}-32-physical/readback.tsv", mask
    )
    for device, mask, _ in measure.CONFIGS for revision in ("base", "final")
}
for row in measure.tsv(root / "results/witnesses.tsv"):
    device, mask = row["device"], int(row["mask"])
    key = (row["shape"], row["ieee"], row["case"])
    native_key = (row["shape"], int(row["ieee"] == "on"), int(row["native_dx10"]),
                  int(row["native_denorm"]), row["case"])
    assert native[native_key] == int(row["native_bits"], 16)
    assert observed["base", device, mask][key] == int(row["base_bits"], 16)
    assert observed["final", device, mask][key] == int(row["candidate_bits"], 16)

container_counts = Counter()
for row in measure.tsv(root / "results/containers.tsv"):
    same = row["base_sha256"] == row["candidate_sha256"]
    assert (row["base_dxv"], row["candidate_dxv"]) == ("pass", "pass")
    assert same == bool(int(row["same_bytes"])) == (row["mode"] != "on")
    if same:
        assert row["base_bytes"] == row["candidate_bytes"]
    container_counts["identical" if same else "changed"] += 1
assert container_counts == {"identical": 156, "changed": 78}
print("Both arithmetic tables and the witness rows regenerated; 468 archived DXV passes.")
