#!/usr/bin/env python3
"""Verify the lane and negative-control tables with an enumerated low-ballot oracle."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import csv
import hashlib
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def read(path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def trial(r):
    return r["card"], int(r["run"]), r["mode"]


def ints(r, fields):
    return tuple(int(r[k]) for k in fields.split())


def validate(folder):
    expected = (HERE / "expected.tsv").read_text()
    assert expected == subprocess.check_output([sys.executable, "-B", HERE / "expected.py"], text=True)
    oracle = {ints(r, "host_width guest_width selected thread"): ints(r, "lo hi chain from_low_ballot")
              for r in read(HERE / "expected.tsv")}
    assert len(oracle) == 384
    trials = {(card, n, mode) for card in ("radeon", "nvidia") for n in (1, 2, 3) for mode in ("rows", "moved")}
    actual = defaultdict(dict)
    lanes = defaultdict(dict)
    hashes = {}
    variants = defaultdict(set)
    summaries = {}
    for r in read(folder / "runs.tsv"):
        key = trial(r)
        assert key in trials and key not in summaries
        summaries[key] = r
    assert set(summaries) == trials
    for r in read(folder / "dxv.tsv"):
        key = trial(r)
        h, g = ints(r, "width guest")
        identity = (h, g)
        assert key in trials and identity not in variants[key]
        variants[key].add(identity)
        assert int(r["bytes"]) > 0 and len(bytes.fromhex(r["sha256"])) == 32
        assert r["validation"] == "passed"
        assert hashes.setdefault(identity, (r["bytes"], r["sha256"])) == (r["bytes"], r["sha256"])
    assert len(hashes) == 5
    for r in read(folder / "host.tsv"):
        key = trial(r)
        h, i, count, lane = ints(r, "width thread count lane")
        assert key in trials and (h, i) not in lanes[key] and count == h
        lanes[key][h, i] = lane
    for r in read(folder / "reads.tsv"):
        key = trial(r)
        index = ints(r, "width guest expected_selection thread")
        assert key in trials and index not in actual[key] and index in oracle
        assert int(r["input_selection"]) == index[2] + 32 * int(key[2] == "moved")
        actual[key][index] = ints(r, "lo hi chain ballot")
    totals = Counter()
    for key in sorted(trials):
        card, run, mode = key
        hosts = (32, 64) if card == "radeon" else (32,)
        expected_pairs = {(h, g) for h in hosts for g in (0, 32, 64) if h != 64 or g != 32}
        assert variants[key] == expected_pairs
        assert set(lanes[key]) == {(h, i) for h in hosts for i in range(64)}
        for width in hosts:
            counts = Counter(lanes[key][width, i] for i in range(64))
            assert counts == {i: 64 // width for i in range(width)}
        assert set(actual[key]) == {k for k in oracle if k[0] in hosts}
        failed = []
        target = []
        for index, values in actual[key].items():
            h, g, selected, i = index
            expected_values = oracle[index]
            assert values[:3] == expected_values[:3]
            if values != expected_values:
                failed.append(index)
            if mode == "moved":
                assert values[3] == 11
                if g == 64 and i >= 33 + selected:
                    target.append(index)
        assert sorted(failed) == sorted(target)
        row = summaries[key]
        assert ints(row, "checked mismatches") == (len(actual[key]), len(failed))
        assert row["status"] == ("FAILED" if failed else "ok")
        totals[mode, "rows"] += len(actual[key])
        totals[mode, "mismatches"] += len(failed)
    assert totals["rows", "rows"] == totals["moved", "rows"] == 1920
    assert totals["rows", "mismatches"] == 0 and totals["moved", "mismatches"] == 360
    print("Verified 1,920 good records, all 360 expected mismatches in 1,920 controls and 1,152 physical lane records")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable Python assertions")
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("data", nargs="?", type=Path, default=HERE / "evidence")
    validate(cli.parse_args().data)
