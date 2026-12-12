#!/usr/bin/env python3
"""Validate libtest results, worker mode and executable identities on Wine."""

import argparse
import csv
from hashlib import sha256
from pathlib import Path
import re

ARMS = ("145c1169", "06e452d9", "f21a0d60", "4649-preserve-pcm")


def executable_receipts(path):
    results = {}
    for row in path.read_text().splitlines():
        digest, name = row.split(maxsplit=1)
        basename = Path(name.lstrip("*")).name
        assert re.fullmatch(r"[0-9a-f]{64}", digest)
        assert basename not in results
        results[basename] = digest
    assert set(results) == {f"{arm}.exe" for arm in ARMS}
    return results


def verify(capture, output, reference, require_nearest):
    seen = executable_receipts(capture / "exe.sha256")
    if reference is not None:
        assert seen == executable_receipts(reference)
    measurements = []
    cases_by_mode = {}
    for arm in ARMS:
        for mode in range(4):
            log = (capture / arm / f"{mode}.log").read_text()
            matches = re.findall(
                r"first_rc=(\d+) second_rc=(\d+) worker_rc=(\d+) frames=(\d+) compared_pcm_lanes=(\d+)", log
            )
            assert len(matches) == 1
            first, second, effective, frames, words = map(int, matches[0])
            assert (first, second, frames, words) == (mode, (mode + 1) % 4, 4, 4096)
            assert 0 <= effective <= 3
            if require_nearest:
                assert effective == 0
            assert len(re.findall(r"^test result: ok\. 1 passed; 0 failed;", log, re.M)) == 1
            data = capture / arm / f"{mode}.tsv"
            with data.open() as stream:
                rows = list(csv.DictReader(stream, delimiter="\t"))
            assert len(rows) == words and all(int(row["worker_rc"]) == effective for row in rows)
            if require_nearest:
                values = [(row["float_bits"], row["pcm"]) for row in rows]
                assert values == cases_by_mode.setdefault(effective, values)
            measurements.append((arm, *matches[0], 1, seen[f"{arm}.exe"], sha256(data.read_bytes()).hexdigest()))
    with output.open("w", newline="") as report:
        writer = csv.writer(report, delimiter="\t", lineterminator="\n")
        writer.writerow(("arm", "first_submitter_rc", "second_submitter_rc", "worker_rc",
                         "frames", "pcm_words_verified_in_ring", "test_passes",
                         "input_exe_sha256", "readback_sha256"))
        writer.writerows(measurements)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--require-nearest", action="store_true",
                        help="require all 16 standard-fixture runs to agree")
    args = parser.parse_args()
    verify(args.capture, args.output, args.reference, args.require_nearest)
