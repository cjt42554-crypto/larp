#!/usr/bin/env python3
"""Validate the independent one-block plain runs and tally every shortfall."""
from argparse import ArgumentParser
import csv
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "kit"))
from matrix import ARMS, verify


def table(path, rows):
    with path.open("w", newline="") as file:
        w = csv.DictWriter(file, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def collect(root, platform, raw):
    target = "host" if platform == "linux" else "x86_64-pc-windows-gnu"
    for arm in ARMS:
        name = arm + "-plain-" + target
        rec = json.loads((root / "bin" / (name + ".json")).read_text())
        assert not rec["latency_hooks"] and rec["commit"] == ARMS[arm] and rec["build_target"] == target
        if raw:
            exe = root / "bin" / (name + (".exe" if platform == "wine" else ""))
            assert sha256(exe.read_bytes()).hexdigest() == rec["binary_sha256"]
    path = root / (platform + "-single-plain")
    with (path / "summary.tsv").open(newline="") as file:
        rows = list(csv.DictReader(file, delimiter="\t"))
    assert len(rows) == 72
    for i, row in enumerate(rows):
        r = i // 6 + 1
        case = ("balanced", "even", "odd")[i % 6 // 2]
        arm = ("base", "head")[(i % 2) ^ ((r - 1) % 2)]
        assert r == int(row["round"]) and int(row["pair_position"]) == 1 + i % 2
        assert case == row["scenario"] == row["case"] and arm == row["arm"]
        assert row["commit"] == ARMS[arm] and row["target"] == target
        assert int(row["workers"]) == (1 if arm == "base" else 2)
        assert all(row[k] == "false" for k in ("period_overridden", "audio_lock", "latency_hooks"))
        assert row["requested_win_priority"] == "1"
        assert [int(row[k]) for k in ("ring", "batch", "ticks", "voices", "contexts", "rate_hz",
                                      "nominal_period_ns", "preflight_pcm_bytes_per_voice", "demand")] == [
                                          1, 1, 400, 16, 32, 48000, 2666666, 256, 6400]
        assert 6400 == int(row["delivered"]) + int(row["missing"])
        assert int(row["missing"]) == int(row["slot_underruns"])
        assert 0 <= int(row["underrun_ticks"]) <= int(row["missing"]) <= 16 * int(row["underrun_ticks"])
        assert 0 <= int(row["dispatch_late_p50_ns"]) <= int(row["dispatch_late_p95_ns"]) <= int(row["dispatch_late_max_ns"])
        assert (int(row["dispatch_late_max_ns"]) >= 2666666) == (int(row["dispatch_late_at_least_period"]) > 0)
        if raw:
            out = (path / f"{r:02d}-{case}-{arm}.log").read_text()
            assert verify(out, arm, False) == {k: v for k, v in row.items() if k not in ("round", "case", "pair_position")}
        yield row


def main():
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path, help="Directory with linux-single-plain, wine-single-plain and bin")
    cli.add_argument("out", type=Path)
    cli.add_argument("--raw", action="store_true", help="Check the original local logs and executable hashes")
    args = cli.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    keys = ("demand", "delivered", "missing", "slot_underruns", "underrun_ticks", "dispatch_late_at_least_period")
    totals, events = [], []
    for platform in ("linux", "wine"):
        data = defaultdict(list)
        for row in collect(args.root, platform, args.raw):
            data[row["case"], row["arm"]].append(row)
            if int(row["missing"]) or int(row["dispatch_late_at_least_period"]):
                events.append(dict(platform=platform, **{k: row[k] for k in (
                    "case", "arm", "round", "pair_position", *keys, "dispatch_late_max_ns")}))
        for (case, arm), group in data.items():
            assert len(group) == 12
            totals.append(dict(platform=platform, scenario=case, arm=arm, processes=len(group),
                               **{k: sum(int(r[k]) for r in group) for k in keys}))
    table(args.out / "delivery.tsv", totals)
    if events:
        table(args.out / "shortfalls-and-late.tsv", events)
    print(f"144 processes, {sum(t['demand'] for t in totals)} requested blocks, {sum(t['missing'] for t in totals)} missing blocks")


if __name__ == "__main__":
    main()
