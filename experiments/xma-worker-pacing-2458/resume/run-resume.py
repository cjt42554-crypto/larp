#!/usr/bin/env python3
"""Run paired XMA activation probes and validate their machine-readable rows."""

import argparse
from collections import defaultdict
import csv
from hashlib import sha256
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys

PLACEMENTS = {"balanced": [2, 3], "even": [2, 4], "odd": [3, 5]}
VARIANTS = ("control", "candidate")


def records(stdout, marker):
    return [dict(word.split("=", 1) for word in line.split()[1:])
            for line in stdout.splitlines() if line.startswith(marker + " ")]


def validate(stdout, variant, placement, cycles, idle, audit):
    metadata = {"variant": variant, "placement": placement, "audit": str(audit).lower()}
    assert records(stdout, "CONFIG") == [{**metadata, "warm_batches": str(cycles), "base_idle_ms": str(idle)}]
    assert records(stdout, "SUMMARY") == [{**metadata, "activations": str(2 + 2 * cycles),
                                            "workers": "2", "checked_pcm": "true"}]
    groups = [("cold-first", [0]), ("prime-other", [1])]
    for batch in range(cycles):
        slots = PLACEMENTS[placement]
        if batch % 2:
            slots = slots[::-1]
        groups.append(("warm-first" if batch == 0 else "resume", slots))
    expected = [(epoch, stage, slot, order)
                for epoch, (stage, slots) in enumerate(groups, start=1)
                for order, slot in enumerate(slots)]
    samples = records(stdout, "SAMPLE")
    actual = [(int(s["epoch"]), s["stage"], int(s["slot"]), int(s["ordinal"])) for s in samples]
    assert actual == expected, (actual, expected)
    for row in samples:
        assert int(row["owner"]) == int(row["slot"]) % 2
        assert int(row["idle_observed_ns"]) >= int(row["idle_requested_ns"]) >= 0
        command = int(row["command_ns"])
        first_pcm = int(row["enable_to_first_pcm_ns"])
        assert command >= 0 and first_pcm >= 0
        assert row["published_before_return"] == str(first_pcm < command).lower()
    wake = records(stdout, "WAKE")
    if audit:
        assert len(wake) == len(groups)
        for epoch, ((stage, slots), count) in enumerate(zip(groups, wake, strict=True), start=1):
            assert (int(count["epoch"]), count["stage"]) == (epoch, stage)
            for owner in (0, 1):
                assert 0 <= int(count[f"owner{owner}"]) <= sum(slot % 2 == owner for slot in slots)
    else:
        assert not wake
    return samples, wake


def write_tsv(path, data):
    if data:
        with path.open("x", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=list(data[0]), delimiter="\t", lineterminator="\n")
            writer.writeheader()
            writer.writerows(data)


def nearest(values, pct):
    return values[(len(values) * pct + 99) // 100 - 1]


def run(args):
    args.out.mkdir(parents=True, exist_ok=False)
    mode = "audit" if args.audit else "latency"
    suffix = ".exe" if "windows" in args.target or os.name == "nt" else ""
    files = {arm: args.bin / mode / arm / f"{arm}-{mode}-{args.target}{suffix}" for arm in VARIANTS}
    for arm, binary in files.items():
        receipt = json.loads(binary.with_suffix(".json").read_text(encoding="utf-8"))
        assert receipt["variant"] == arm and receipt["mode"] == mode
        assert sha256(binary.read_bytes()).hexdigest() == receipt["binary_sha256"]
    env = os.environ.copy()
    for name in ("LARP_XMA_DUMP", "LARP_AUDIO_LOCK", "LARP_VOICE_LOG"):
        env.pop(name, None)
    env["LARP_XMA_PRIORITY"] = "1"
    rows, wakes = [], []
    for repeat, placement in itertools.product(range(1, args.rounds + 1), args.placement):
        order = VARIANTS if repeat % 2 else VARIANTS[::-1]
        for position, arm in enumerate(order, start=1):
            command = [str(files[arm]), placement, str(args.cycles), str(args.idle_ms)]
            if args.wine:
                assert "windows" in args.target and sys.platform == "linux"
                command.insert(0, str(args.wine))
            proc = subprocess.run(command, env=env, cwd=args.out, text=True, capture_output=True,
                                  timeout=args.cycles * (args.idle_ms / 1000 + 0.04) + 30)
            path = args.out / f"{repeat:03}-{placement}-{arm}.log"
            path.write_text(proc.stdout + proc.stderr, encoding="utf-8")
            proc.check_returncode()
            samples, wake = validate(proc.stdout, arm, placement, args.cycles, args.idle_ms, args.audit)
            shared = {"repeat": repeat, "position": position, "variant": arm, "placement": placement}
            rows.extend({**shared, **row} for row in samples)
            wakes.extend({**shared, **row} for row in wake)
    write_tsv(args.out / "samples.tsv", rows)
    write_tsv(args.out / "wake-audit.tsv", wakes)
    if not args.audit:
        values = defaultdict(list)
        for row in rows:
            key = tuple(row[name] for name in ("variant", "placement", "stage"))
            values[key].append(int(row["enable_to_first_pcm_ns"]))
        summary = []
        for (arm, placement, stage), data in sorted(values.items()):
            data.sort()
            summary.append({"variant": arm, "placement": placement, "stage": stage, "samples": len(data),
                            "entry_to_first_pcm_p50_ns": nearest(data, 50),
                            "entry_to_first_pcm_p95_ns": nearest(data, 95),
                            "entry_to_first_pcm_max_ns": data[-1]})
        write_tsv(args.out / "summary.tsv", summary)
    print(f"Validated {len(rows)} activations in {2 * args.rounds * len(args.placement)} processes ({mode})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bin", type=lambda path: Path(path).resolve())
    parser.add_argument("out", type=lambda path: Path(path).resolve())
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--cycles", type=int, default=4)
    parser.add_argument("--idle-ms", type=int, default=20)
    parser.add_argument("--placement", nargs="+", choices=PLACEMENTS, default=list(PLACEMENTS))
    parser.add_argument("--target", default="host")
    parser.add_argument("--wine", type=Path)
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.rounds <= 100 or not 2 <= args.cycles <= 1000 or not 10 <= args.idle_ms <= 500:
        parser.error("rounds must be 1–100, cycles 2–1000 and idle-ms 10–500")
    if len(set(args.placement)) != len(args.placement):
        parser.error("placements must be distinct")
    run(args)
