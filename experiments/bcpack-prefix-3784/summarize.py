"""Verify both CPU runs and aggregate observations by format and block count."""

import csv
import sys
from collections import Counter
from pathlib import Path


EXPECTED_ROWS = {"bc1": 49, "bc3": 49, "bc4": 49, "bc5": 49, "bc6h": 497, "bc7": 334}
EXPECTED_BLOCKS = {1, 2, 17, 32, 64, 255, 256, 257, 1024}
INPUTS = (
    "original", "zero_pad_8", "nonzero_pad_1", "mixed_pad_31", "nonzero_pad_257",
    "short_header", "half_stream", "missing_last",
)
OUTCOMES = ("gdk_match", "unchanged_error", "changed_error", "different_output")


def read(path, run, version):
    rows = {}
    source_rows = Counter()
    sizes = {fmt: set() for fmt in EXPECTED_ROWS}
    with Path(path).open(newline="") as file:
        for row in csv.DictReader(file, delimiter="\t"):
            assert row["run"] == run
            assert row["avx2"] == ("true" if run == "native" else "false")
            assert row["version"] == version
            fmt, blocks, fixture, kind = row["format"], int(row["blocks"]), int(row["row"]), row["input"]
            assert fmt in EXPECTED_ROWS and blocks in EXPECTED_BLOCKS and kind in INPUTS
            key = fmt, blocks, fixture, row["case"], kind
            assert key not in rows
            outcomes = row["base"], row["head"], row["strict"]
            assert set(outcomes) <= set(OUTCOMES)
            rows[key] = outcomes
            if kind == "original":
                source_rows[fmt] += 1
                sizes[fmt].add(blocks)
    assert source_rows == EXPECTED_ROWS
    assert all(value == EXPECTED_BLOCKS for value in sizes.values())
    assert len(rows) == len(INPUTS) * sum(EXPECTED_ROWS.values())
    return rows


def main(args):
    native_original, native_patched, qemu_original, qemu_patched = args
    original = read(native_original, "native", "original")
    patched = read(native_patched, "native", "patched")
    assert original == read(qemu_original, "qemu-scalar", "original")
    assert patched == read(qemu_patched, "qemu-scalar", "patched")
    assert original.keys() == patched.keys()
    counts = Counter()
    for (fmt, blocks, fixture, case, kind), (base, head, strict) in original.items():
        new_base, new_head, new_strict = patched[fmt, blocks, fixture, case, kind]
        assert (new_base, new_strict) == (base, strict)
        assert strict == head
        assert new_head == ("gdk_match" if kind in INPUTS[:5] else "unchanged_error")
        counts[fmt, blocks, kind, base, head, new_head] += 1
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(("format", "blocks", "input", "main", "head", "candidate", "fixtures_per_cpu"))
    for fmt, blocks, kind, base, head, candidate in sorted(counts):
        writer.writerow((fmt, blocks, kind, base, head, candidate,
                         counts[fmt, blocks, kind, base, head, candidate]))


if __name__ == "__main__":
    main(sys.argv[1:])
