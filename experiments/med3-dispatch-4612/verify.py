#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Validate the dispatch, lane tags, MODE readback, and raw MED3 result."""

import argparse
from collections import defaultdict
import csv
from itertools import product
from pathlib import Path

from readback import NEG, ROWS, TRIPLES


def verify(path, output):
    dispatches = defaultdict(list)
    measured = {}
    with path.open() as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            wave, initial, dispatch, requested, sgpr = (int(row[k]) for k in (
                "wave", "initial", "dispatch", "requested", "sgpr_requested"))
            index = int(row["index"])
            key = wave, initial, dispatch
            assert row["symbol"] == f"med3_w{wave}_i{initial}", row
            assert requested == sgpr == (0, 1, 0)[dispatch], row
            assert int(row["mode_entry"], 16) == (0xc0 | (initial << 9)), row
            assert int(row["mode_before_med3"], 16) == (0xc0 | (requested << 9)), row
            assert 0 <= index < ROWS, row
            assert int(row["tag"], 16) == 0x46120000 | index, row
            assert (int(row["group"]), int(row["workitem"]), int(row["lane"])) == (index // 64, index % 64, index % wave), row

            position, sign, operands = TRIPLES[index % len(TRIPLES)]
            assert (int(row["nan_position"]), row["sign"]) == (position, sign), row
            assert tuple(int(row[k], 16) for k in "abc") == operands, row
            # One signaling NaN and finite neighbors -1 and +1. The ordered
            # AMD min3 skips a NaN with IEEE clear. With IEEE set the first
            # signaling pair quiets it, leaving the third number to win.
            expected = NEG if not requested else operands[2] | ((1 << 22) if position == 2 else 0)
            actual = int(row["result"], 16)
            assert actual == expected, row
            assert measured.setdefault((requested, operands), actual) == actual, row
            dispatches[key].append(index)

    assert set(dispatches) == set(product((32, 64), (0, 1), range(3)))
    assert all(sorted(indexes) == list(range(ROWS)) for indexes in dispatches.values())
    assert len(measured) == 2 * len(TRIPLES)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "dispatches.tsv").open("w", newline="") as stream:
        rows = csv.writer(stream, delimiter="\t", lineterminator="\n")
        rows.writerow(("wave", "initial_ieee", "dispatch", "sgpr_requested", "mode_entry", "mode_before_med3", "rows"))
        for (wave, initial, dispatch), indexes in sorted(dispatches.items()):
            requested = (0, 1, 0)[dispatch]
            rows.writerow((wave, initial, dispatch, requested, f"{0xc0 | (initial << 9):08x}",
                           f"{0xc0 | (requested << 9):08x}", len(indexes)))

    with (output / "cases.tsv").open("w", newline="") as stream:
        rows = csv.writer(stream, delimiter="\t", lineterminator="\n")
        rows.writerow(("nan_sign", "nan_position", "a", "b", "c", "ieee0", "ieee1"))
        for position, sign, operands in TRIPLES:
            rows.writerow((sign, position, *(f"{v:08x}" for v in operands),
                           f"{measured[0, operands]:08x}", f"{measured[1, operands]:08x}"))
    print(f"{len(dispatches)} dispatches, {len(dispatches) * ROWS} lanes passed raw MODE, ABI and result checks")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("readback", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    opts = parser.parse_args()
    verify(opts.readback, opts.output)


if __name__ == "__main__":
    main()
