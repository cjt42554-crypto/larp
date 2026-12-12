"""Verify all per-case fields and summarize exact comparisons against the preceding head."""
from collections import Counter, defaultdict
import csv
from pathlib import Path
import sys

SIZES = {1, 2, 17, 32, 64, 255, 256, 257, 1024}
ROWS = {"bc1": 49, "bc3": 49, "bc4": 49, "bc5": 49, "bc6h": 497, "bc7": 334}
KINDS = ("original", "zero_pad_8", "nonzero_pad_1", "mixed_pad_31", "nonzero_pad_257",
         "short_header", "half_stream", "missing_last", "next_stream")
CPUS = ("native", "qemu-avx2", "qemu-scalar")


def outcomes(output, run, arm):
    stem = output / f"{run}-{arm}"
    assert "test result: ok. 5 passed; 0 failed" in stem.with_suffix(".txt").read_text()
    rows = {}
    seen = defaultdict(set)
    sizes = defaultdict(set)
    positions = {}
    with stem.with_suffix(".tsv").open() as f:
        for record in csv.DictReader(f, delimiter="\t"):
            assert record["cpu"] == run
            assert record["avx2"] == ("false" if run == "qemu-scalar" else "true")
            assert record["version"] == ("0.1.2" if arm == "old" else "0.2.0")
            fmt, length = record["format"], int(record["blocks"])
            row, used, kind = int(record["row"]), int(record["consumed"]), record["input"]
            assert fmt in ROWS and length in SIZES and used > 1 and kind in KINDS
            seen[fmt].add(row)
            sizes[fmt].add(length)
            key = fmt, row, kind
            assert key not in rows
            assert positions.setdefault((fmt, row), (length, used)) == (length, used)
            expected = kind in KINDS[:2] or (arm == "head" and kind in (*KINDS[2:5], KINDS[8]))
            assert record["wrapper"] == ("gdk_match" if expected else "unchanged_error"), key
            assert record["chunk"] == ("match" if expected else "refused"), key
            rows[key] = length, used, record["wrapper"], record["chunk"]
    assert all(seen[fmt] == set(range(count)) and sizes[fmt] == SIZES for fmt, count in ROWS.items())
    assert len(rows) == sum(ROWS.values()) * len(KINDS)
    return rows


def main(path):
    runs = {}
    for arm in ("old", "head"):
        reference = outcomes(path, CPUS[0], arm)
        for cpu in CPUS[1:]:
            assert outcomes(path, cpu, arm) == reference
        runs[arm] = reference
    assert runs["old"].keys() == runs["head"].keys()
    totals = Counter()
    for key, (size, consumed, status, chunk) in runs["head"].items():
        prior_size, prior_consumed, prev, prev_chunk = runs["old"][key]
        assert (size, consumed) == (prior_size, prior_consumed)
        totals[key[0], size, key[2], prev, status, prev_chunk, chunk] += 1
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(("format", "blocks", "input", "old_wrapper", "new_wrapper",
                     "old_chunk", "new_chunk", "rows_per_cpu"))
    for row, count in sorted(totals.items()):
        writer.writerow((*row, count))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without Python optimization")
    main(Path(sys.argv[1]))
