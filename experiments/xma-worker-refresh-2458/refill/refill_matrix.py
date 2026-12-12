#!/usr/bin/env python3
"""Run paired refill probes and independently match the optional raw rows."""

import argparse
from collections import defaultdict
import csv
import os
from pathlib import Path
import subprocess
import sys


def groups(output):
    result = defaultdict(list)
    for line in output.splitlines():
        kind, *items = line.split()
        result[kind].append(dict(item.split("=", 1) for item in items))
    return result


def check_metrics(row, first, last, rank):
    assert int(row["paired_requests"]) == len(first) == len(last)
    for pct in (50, 95):
        assert row[f"first_p{pct}_ns"] == rank(first, pct)
        assert row[f"last_p{pct}_ns"] == rank(last, pct)


def check_raw(run, phase, rx, tx, row, rank):
    ring, batch = int(run["ring"]), int(run["batch"])
    slot = int(row["slot"])
    worker = slot % 2 if run["arm"] == "head" else 0
    phase_end = int(phase["wall_ns"])
    active = run["scenario"] in ("balanced", "even", "odd")
    assert len(tx) == ring + int(row["paired_blocks"])
    tx_times = []
    for ordinal, pub in enumerate(tx, 1):
        assert int(pub["seq"]) == ordinal
        assert int(pub["worker"]) == worker
        assert int(pub["write"]) == (ordinal - 1) % ring
        tx_times.append(int(pub["at_ns"]))
    assert tx_times == sorted(tx_times)
    assert tx_times[ring - 1] <= 0
    tail = [at - phase_end for at in tx_times if at > phase_end]
    assert len(tail) == int(row["tail_published_blocks"])
    assert max(tail, default=0) == int(row["tail_last_publish_ns"])

    first, last = [], []
    consumed = partial = first_tail = last_tail = 0
    previous = 0
    for ordinal, release in enumerate(rx, 1):
        count, read, write = (int(release[key]) for key in ("accepted", "read", "write"))
        assert int(release["request"]) == ordinal
        assert read == consumed % ring and 0 <= write < ring
        if release["writable"] == "0":
            assert read == write
            seen = ring
        else:
            assert release["writable"] == "1"
            seen = (write + ring - read) % ring
        assert 0 < count == min(seen, batch)
        first_seq = ring + consumed + 1
        last_seq = first_seq + count - 1
        assert int(release["first_seq"]) == first_seq and int(release["last_seq"]) == last_seq
        consumed += count
        partial += int(count < batch)
        submitted = int(release["at_ns"])
        assert previous <= submitted <= phase_end
        previous = submitted
        if not active:
            assert release["first_ns"] == release["last_ns"] == "NA"
            continue
        first_at, last_at = tx_times[first_seq - 1], tx_times[last_seq - 1]
        f_wait, l_wait = first_at - submitted, last_at - submitted
        assert 0 <= f_wait <= l_wait
        assert int(release["first_ns"]) == f_wait and int(release["last_ns"]) == l_wait
        first.append(f_wait)
        last.append(l_wait)
        first_tail += int(first_at > phase_end)
        last_tail += int(last_at > phase_end)

    assert len(rx) == int(row["accepted_requests"])
    assert consumed == int(row["accepted_blocks"])
    assert partial == int(row["partial_requests"])
    assert first_tail == int(row["first_in_tail"]) and last_tail == int(row["last_in_tail"])
    check_metrics(row, first, last, rank)
    return first, last


def validate(output, arm, raw, common):
    run = common.verify(output, arm, False)
    all_rows = groups(output)
    total, = all_rows["REFILL"]
    assert total["raw"] == str(raw).lower()
    assert total["prefill_per_slot"] == run["ring"]
    active = run["scenario"] in ("balanced", "even", "odd")
    assert total["active"] == str(active).lower()
    voices = {int(row["slot"]): row for row in all_rows["VOICE"]}
    slots = {int(row["slot"]): row for row in all_rows["REFILL_SLOT"]}
    assert set(slots) == set(voices) and len(slots) == len(all_rows["REFILL_SLOT"])
    assert int(total["accepted_blocks"]) == int(run["delivered"])
    summed = ["accepted_requests", "partial_requests", "paired_requests", "unpaired_requests",
              "accepted_blocks", "paired_blocks", "unpaired_blocks", "tail_published_blocks",
              "first_in_tail", "last_in_tail"]
    for key in summed:
        assert int(total[key]) == sum(int(row[key]) for row in slots.values())
    assert int(total["tail_last_publish_ns"]) == max(int(row["tail_last_publish_ns"]) for row in slots.values())
    for slot, stats in slots.items():
        voice = voices[slot]
        accepted = int(stats["accepted_blocks"])
        requests = int(stats["accepted_requests"])
        assert accepted == int(voice["delivered"])
        assert requests + int(voice["empty_ticks"]) == (int(run["ticks"]) if run["scenario"] != "idle" else 0)
        assert int(stats["partial_requests"]) + int(voice["empty_ticks"]) == int(voice["underruns"])
        assert int(stats["paired_blocks"]) == (accepted if active else 0)
        assert int(stats["unpaired_blocks"]) == (0 if active else accepted)
        assert int(stats["paired_requests"]) == (requests if active else 0)
        assert int(stats["unpaired_requests"]) == (0 if active else requests)
        if requests > 0 and active:
            assert 0 <= int(stats["first_in_tail"]) <= int(stats["last_in_tail"]) <= requests
            for pct in (50, 95):
                assert 0 <= int(stats[f"first_p{pct}_ns"]) <= int(stats[f"last_p{pct}_ns"])
        else:
            check_metrics(stats, [], [], common.nearest_rank)
    if raw:
        rx, tx = defaultdict(list), defaultdict(list)
        for row in all_rows["RELEASE"]:
            rx[int(row["slot"])].append(row)
        for row in all_rows["PUBLICATION"]:
            tx[int(row["slot"])].append(row)
        assert set(rx) <= set(slots) and set(tx) == set(slots)
        first, last = [], []
        for slot, row in slots.items():
            left, right = check_raw(run, run, rx[slot], tx[slot], row, common.nearest_rank)
            first.extend(left)
            last.extend(right)
        check_metrics(total, first, last, common.nearest_rank)
    return run | total


def matrix(args):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(args.parallel.resolve()))
    import matrix as common

    specs = args.spec or [(4, 4), (12, 4), (1, 1)]
    cases = [(f"{scenario}-{ring}x{batch}", scenario, args.ticks, args.voices, ring, batch)
             for ring, batch in specs for scenario in args.scenarios]
    if args.smoke:
        cases = [(name, scenario, 12, 4, ring, batch) for name, scenario, _, _, ring, batch in cases]
        cases += [("partial", "balanced", 12, 2, 3, 4), ("starved", "starved", 10, 2, 5, 2)]
    raw = args.raw or args.smoke
    env = os.environ | {"XMA_REFILL_RAW": "1" if raw else "0"}
    suffix = ".exe" if os.name == "nt" or args.wine else ""
    args.out.mkdir(parents=True, exist_ok=True)
    rows = []
    for index in range(args.rounds):
        order = ("base", "head") if index % 2 == 0 else ("head", "base")
        for name, scenario, ticks, voices, ring, batch in cases:
            for position, arm in enumerate(order, 1):
                binary = args.bin.resolve() / f"{arm}-refill-{args.target}{suffix}"
                command = [str(binary), scenario, *map(str, (ticks, voices, ring, batch))]
                if args.wine:
                    command.insert(0, str(args.wine))
                period = batch * 128 / 48_000
                if args.period_us is not None:
                    command.append(str(args.period_us))
                    period = args.period_us / 1_000_000
                result = subprocess.run(command, env=env, text=True, capture_output=True,
                                        timeout=12 + ticks * period)
                log = args.out / f"{index + 1:02d}-{name}-{arm}.log"
                import gzip
                with gzip.open(str(log) + ".gz", "wt", compresslevel=1, encoding="utf-8") as f:
                    f.write(result.stdout)
                if result.returncode != 0:
                    raise RuntimeError(f"{log.name} exited {result.returncode}\n{result.stderr}")
                values = validate(result.stdout, arm, raw, common)
                rows.append({"round": index + 1, "pair_position": position, "case": name} | values)
                print(f"{log.name} validated", flush=True)
    with (args.out / "summary.tsv").open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0], delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def ring_batch(text):
    try:
        ring, batch = map(int, text.split("/"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("spec must be RING/BATCH") from exc
    if min(ring, batch) < 1 or max(ring, batch) > 31:
        raise argparse.ArgumentTypeError("ring and batch must be between 1 and 31")
    return ring, batch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parallel", type=Path, help="xma-parallel public source directory")
    parser.add_argument("bin", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--target", default="host")
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--ticks", type=int, default=300)
    parser.add_argument("--voices", type=int, default=8)
    parser.add_argument("--scenarios", nargs="+", choices=("idle", "balanced", "even", "odd", "starved"),
                        default=("balanced", "even", "odd"))
    parser.add_argument("--spec", action="append", type=ring_batch)
    parser.add_argument("--period-us", type=int)
    parser.add_argument("--raw", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--wine", type=Path, help="Use Wine for a Windows GNU process on Linux")
    args = parser.parse_args()
    if args.wine and (os.name == "nt" or "windows" not in args.target):
        parser.error("--wine requires a Windows target on a Unix host")
    if min(args.rounds, args.ticks, args.voices) < 1:
        parser.error("rounds, ticks and voices must be positive")
    if args.period_us is not None and (args.period_us < 1 or args.smoke):
        parser.error("a positive custom period can be used outside --smoke")
    matrix(args)


if __name__ == "__main__":
    main()
