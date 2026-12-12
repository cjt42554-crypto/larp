#!/usr/bin/env python3
"""Run paired probe processes and cross-check their summaries and raw latency observations."""

import argparse
from collections import defaultdict
import csv
import os
from pathlib import Path
import subprocess

from build import ARMS

CHANNELS = 2
PCM_FRAMES_PER_BLOCK = 256 // (2 * CHANNELS)
PCM_BLOCKS_PER_XMA_FRAME = 512 // PCM_FRAMES_PER_BLOCK


def nearest_rank(values, percentile):
    if not values:
        return "NA"
    return str(sorted(values)[(len(values) * percentile + 99) // 100 - 1])


def verify(run_output, arm, latency):
    groups = defaultdict(list)
    for line in run_output.splitlines():
        kind, *items = line.split()
        groups[kind].append(dict(item.split("=", 1) for item in items))
    run, = groups["RUN"]
    phase, = groups["PHASE"]
    assert run["arm"] == arm and run["commit"] == ARMS[arm]
    assert run["latency_hooks"] == str(latency).lower()
    assert int(run["channels"]) == CHANNELS
    assert int(run["workers"]) == (2 if arm == "head" else 1)
    voice_count, ticks, size, batch = (int(run[key]) for key in ("voices", "ticks", "ring", "batch"))
    assert int(run["contexts"]) == 2 * voice_count
    assert int(phase["preflight_pcm_bytes_per_voice"]) == min(size, 8) * 256
    assert int(phase["wall_ns"]) >= ticks * int(run["nominal_period_ns"])
    assert abs(float(phase["process_cpu_pct"]) - 100 * int(phase["process_cpu_ns"]) / int(phase["wall_ns"])) <= 1e-6
    scenario = run["scenario"]
    stride = 2 if scenario in ("even", "odd") else 1
    slots = [i * stride + int(scenario == "odd") for i in range(voice_count)]
    demand_per_voice = 0 if scenario == "idle" else ticks * batch
    assert sorted(int(voice["slot"]) for voice in groups["VOICE"]) == slots
    for voice in groups["VOICE"]:
        assert int(voice["demand"]) == demand_per_voice
        delivered, missing = int(voice["delivered"]), int(voice["missing"])
        assert 0 <= delivered <= demand_per_voice and delivered + missing == demand_per_voice
        published, remaining = int(voice["published_total"]), int(voice["ring_blocks_after_phase"])
        assert 0 <= remaining <= size and published == delivered + remaining
        assert int(voice["good_frames_total"]) == (published + PCM_BLOCKS_PER_XMA_FRAME - 1) // PCM_BLOCKS_PER_XMA_FRAME
        empty_ticks, misses = int(voice["empty_ticks"]), int(voice["underruns"])
        assert 0 <= empty_ticks <= misses <= min(ticks, missing)
        if scenario == "starved":
            assert delivered == size and remaining == 0
            assert misses == ticks - size // batch
            assert empty_ticks == ticks - (size + batch - 1) // batch
    for field in ("demand", "delivered", "missing"):
        assert int(phase[field]) == sum(int(v[field]) for v in groups["VOICE"])
    assert int(phase["slot_underruns"]) == sum(int(v["underruns"]) for v in groups["VOICE"])
    assert max(int(v["underruns"]) for v in groups["VOICE"]) <= int(phase["underrun_ticks"]) <= min(ticks, int(phase["slot_underruns"]))
    for endpoint in ("before", "after"):
        assert 0 < int(phase[f"rss_{endpoint}_bytes"]) <= int(phase[f"lifetime_peak_rss_{endpoint}_bytes"])
    if scenario == "idle":
        assert phase["dispatch_late_p95_ns"] == "NA"
    else:
        assert 0 <= int(phase["dispatch_late_p50_ns"]) <= int(phase["dispatch_late_p95_ns"]) <= int(phase["dispatch_late_max_ns"])
    if not latency:
        assert not groups["LATENCY"] and not groups["FRAME"]
        return run | phase

    total_lat, = groups["LATENCY"]
    assert sorted(int(row["slot"]) for row in groups["LATENCY_SLOT"]) == slots
    samples = defaultdict(list)
    for row in groups["FRAME"]:
        slot = int(row["slot"])
        start = int(row["start_ns"])
        elapsed = int(row["decode_to_ring_ns"])
        assert slot in slots and int(row["worker"]) == (slot % 2 if arm == "head" else 0)
        assert start >= 0 and elapsed >= 0 and start + elapsed <= int(phase["wall_ns"])
        samples[slot].append(elapsed)
    for row in groups["LATENCY_SLOT"]:
        slot = int(row["slot"])
        assert int(row["worker"]) == (slot % 2 if arm == "head" else 0)
        check_quantiles(row, samples[slot])
    check_quantiles(total_lat, [elapsed for rows in samples.values() for elapsed in rows])
    if scenario in ("idle", "starved"):
        assert total_lat["samples"] == "0"
    return run | phase | total_lat


def check_quantiles(row, values):
    assert int(row["samples"]) == len(values)
    for pct in (50, 95):
        assert row[f"decode_to_ring_p{pct}_ns"] == nearest_rank(values, pct)


def run_matrix(args):
    cases = [
        ("idle", "idle", 12, 4, 12, 4),
        ("balanced-1", "balanced", 20, 1, 1, 1),
        ("balanced", "balanced", 24, 4, 12, 4),
        ("even", "even", 24, 4, 12, 4),
        ("odd", "odd", 24, 4, 12, 4),
        ("starved", "starved", 10, 2, 5, 2),
    ] if args.smoke else [
        (scenario, scenario, args.ticks, args.voices, args.ring, args.batch)
        for scenario in args.scenarios
    ]
    latency = args.kind == "latency"
    suffix = ".exe" if os.name == "nt" or args.wine else ""
    env = os.environ | {"XMA_PROBE_RAW": "1" if latency else "0"}
    args.out.mkdir(parents=True, exist_ok=True)
    rows = []
    for round_index in range(args.rounds):
        order = ("base", "head") if round_index % 2 == 0 else ("head", "base")
        for name, scenario, ticks, voices, ring, batch in cases:
            for position, arm in enumerate(order, 1):
                binary = args.binaries.resolve() / f"{arm}-{args.kind}-{args.target}{suffix}"
                command = [str(binary), scenario, *map(str, (ticks, voices, ring, batch))]
                if args.wine:
                    command.insert(0, str(args.wine))
                if args.period_us is not None:
                    command.append(str(args.period_us))
                period_seconds = args.period_us / 1_000_000 if args.period_us else batch * PCM_FRAMES_PER_BLOCK / 48_000
                output = subprocess.run(command, env=env, capture_output=True, text=True,
                                        timeout=10 + ticks * period_seconds)
                log = args.out / f"{round_index + 1:02d}-{name}-{arm}.log"
                log.write_text(output.stdout, encoding="utf-8")
                if output.returncode != 0:
                    raise RuntimeError(f"{log.name} exited {output.returncode}\n{output.stderr}")
                row = verify(output.stdout, arm, latency)
                rows.append({"round": round_index + 1, "pair_position": position, "case": name} | row)
                print(f"{log.name} validated", flush=True)
    with (args.out / "summary.tsv").open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0], delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    scenarios = ["idle", "balanced", "even", "odd", "starved"]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--kind", choices=["plain", "latency"], default="plain")
    parser.add_argument("--target", default="host")
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--scenarios", nargs="+", choices=scenarios, default=scenarios)
    parser.add_argument("--ticks", type=int, default=300)
    parser.add_argument("--voices", type=int, default=8)
    parser.add_argument("--ring", type=int, default=12)
    parser.add_argument("--batch", type=int, default=4)
    parser.add_argument("--period-us", type=int)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--wine", type=Path, help="Use a dedicated Wine prefix for Windows GNU on Linux")
    args = parser.parse_args()
    if args.wine and (os.name == "nt" or "windows" not in args.target):
        parser.error("--wine requires a Windows target on a Unix host")
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    if args.smoke and args.period_us is not None:
        parser.error("--smoke uses the nominal playback rate")
    run_matrix(args)


if __name__ == "__main__":
    main()
