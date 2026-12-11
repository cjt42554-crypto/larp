#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Regenerate the timing table and the numeric checks from source-only records."""
import struct
import sys
from collections import Counter
from functools import lru_cache

sys.dont_write_bytecode = True

from analyze import HERE, PROFILES, sha, table, timing_rows
from prepare import CLASSES, LANE_CASES, OPERATIONS, STEPS, checksum, expected


def verify_manifest():
    names = set()
    for line in (HERE / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        path = HERE / name
        assert path.resolve().is_relative_to(HERE) and name not in names, name
        assert sha(path.read_bytes()) == digest, name
        names.add(name)
    assert names
    return len(names)


@lru_cache
def timing_digest(lanes):
    assert lanes % LANE_CASES == 0
    lane_words = [word for i in range(LANE_CASES) for word in checksum(expected(CLASSES["common"], i, False))]
    digest = 0xcbf29ce484222325
    for _ in range(lanes // LANE_CASES):
        for word in lane_words:
            digest = ((digest ^ word) * 0x100000001b3) & 0xffffffffffffffff
    return f"{digest:016x}"


def main():
    hashes = verify_manifest()
    data = HERE / "data"
    audits = table(data / "correctness.tsv")
    shaders = table(data / "shaders.tsv")
    radv = table(data / "radv-subgroups.tsv")
    rebuilt = []
    assert len(audits) == len(shaders) == 32
    assert len(radv) == 8
    assert all(r["api_subgroup_size"] == r["min_subgroup_size"] == r["max_subgroup_size"] == r["guest_wave"] for r in radv)
    for gpu, guest, host, pci, driver in PROFILES:
        cases = [r for r in audits if (r["gpu"], r["guest_wave"]) == (gpu, str(guest))]
        assert len(cases) == 8
        errors = {}
        for row in cases:
            name = row["input"]
            roots = CLASSES[name]
            mode = gpu == "nvidia" and row["switch"] == "on"
            actual = [word for i in range(LANE_CASES) for word in expected(roots, i, mode)]
            refs = [[word for i in range(LANE_CASES) for word in expected(roots, i, rne)] for rne in (False, True)]
            assert len(actual) * 2 == int(row["checked"]) == LANE_CASES * STEPS * 2
            assert sha(struct.pack(f"<{len(actual)}I", *actual)) == row["readback_sha256"]
            counts = [
                sum((a & mask) != (b & mask) for a, b in zip(actual, ref) for mask in (0xffff, 0xffff0000))
                for ref in refs
            ]
            assert counts == [int(row["rtz_errors"]), int(row["rne_errors"])]
            errors[row["operation"], name, row["switch"]] = counts[0]
        folder = data / "timing" / f"{gpu}-{guest}"
        for row in table(folder / "readbacks.tsv"):
            assert timing_digest(int(row["lanes"])) == row["digest"]
        assert Counter(r["operation"] for r in cases) == {name: 4 for name in OPERATIONS}
        rebuilt.extend(timing_rows(folder, errors, gpu, guest, host, pci, driver))
    assert [{k: str(v) for k, v in r.items()} for r in rebuilt] == table(data / "summary.tsv")
    print(f"Verified {hashes} file hashes, {len(rebuilt) * 128} timestamp pairs, "
          f"{len(shaders)} shader rows and {len(audits)} numerical rows")


if __name__ == "__main__":
    main()
