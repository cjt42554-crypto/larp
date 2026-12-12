#!/usr/bin/env python3
"""Audit raw formula dispatch captures and write path-free evidence tables."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from hashlib import sha256
from itertools import product
from pathlib import Path
import re
from statistics import median, quantiles
import struct
import sys

ROOT = Path(__file__).resolve().parent
ARMS = ("mainline", "pr")
DEVICES = {"nvidia-1000000": "10de:2d59", "radeon-1000000": "1002:13c0",
           "radeon-2097152": "1002:13c0"}
PROJECTS = {
    "options": ("formula-options", ("scoped", "stream", "wave-scoped", "stream-join", "wave")),
    "rounds": ("formula-rounds", ("join", "ping", "rolling", "ping-join", "rolling-full", "rolling-first")),
    "confirm": ("formula-rounds/confirm", ("join", "ping-join", "rolling")),
}
TIMED = ("short-g1", "short-g8", "long-g1", "long-g8")
FORWARD_ORDER = ("short-g1", "long-g8", "short-g8", "long-g1")
CASES = {"values": (*TIMED, "partial-g1", "edge-g1", "split-g1", "zero-width-g1", "zero-round-g1"),
         "diagnostic": ("slot-snapshot-g1", "slot-chain-g1"),
         "mixed-width": ("mixed-width-g1",), "split-width": ("split-width-g1",),
         "forward": FORWARD_ORDER, "reverse": FORWARD_ORDER[::-1]}
STAGES = ("probe", *CASES)
REPLICAS = {"values": 3, "diagnostic": 12, "mixed-width": 3, "split-width": 3, "forward": 1, "reverse": 1}
PAIR_IDS = set(product(range(2), range(64)))
READBACK_FIELDS = ("stage", "fixture", "arm", "oracle", "conversion_mode", "dxil_receipt_checked", "groups",
                   "same_slot_cross_lane", "earlier_slot_cross_lane", "later_slot_cross_lane", "cross_round",
                   "words_per_dispatch", "dispatches", "failing_dispatches", "min_wrong_words",
                   "max_wrong_words", "total_wrong_words")
TIMING_FIELDS = ("stage", "fixture", "recorded_pairs", "valid_pairs", "rejected_pairs", "mainline_p50_us",
                 "pr_p50_us", "mainline_p95_us", "pr_p95_us", "paired_median_pct", "paired_q1_pct",
                 "paired_q3_pct", "AB_median_pct", "BA_median_pct")


def table(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def write(path, columns, rows):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def indexed(rows, fields):
    entries = {tuple(row[field] for field in fields): row for row in rows}
    assert len(entries) == len(rows), (fields, "duplicate table key")
    return entries


@dataclass(frozen=True)
class Oracle:
    work: list[int]
    output: list[int]
    metadata: dict


def oracles(root, replay):
    sys.dont_write_bytecode = True
    sys.path.extend(map(str, (ROOT / "base", ROOT)))
    from fixture import CASES as STANDARD, build_case
    from mixed_width import generated as mixed
    from split_width import generated as split

    expected = {}
    for mode in ("nearest", "toward-zero"):
        cases = {}
        for case in STANDARD:
            _, data, meta = build_case(case, mode)
            cases[case.name] = Oracle(data[-2], data[-1], meta)
        expected[mode] = cases
    for name, generate in (("mixed-width-g1", mixed), ("split-width-g1", split)):
        _, buffers, *_ = generate()
        oracle = Oracle(buffers[-2], buffers[-1], {})
        for cases in expected.values():
            cases[name] = oracle
    return expected


def verify_readbacks(directory, stage, rounding, oracle_by_name, seen_inodes):
    recorded = indexed(table(directory / "readbacks.tsv"), ("fixture", "role", "iteration", "buffer"))
    expected_files = {f"{case}-{arm}.bin" for case in CASES[stage] for arm in ARMS}
    assert {file.name for file in directory.glob("*.bin")} == expected_files, directory
    rows = []
    for case in CASES[stage]:
        oracle = oracle_by_name[case]
        expected = (*oracle.work, *oracle.output)
        size = len(expected)
        codec = struct.Struct(f"<{size}I")
        reference = codec.pack(*expected)
        replicas = REPLICAS[stage]
        meta = oracle.metadata
        for arm in ARMS:
            source = directory / f"{case}-{arm}.bin"
            attrs = source.stat()
            inode = (attrs.st_dev, attrs.st_ino)
            assert inode not in seen_inodes, (source, "reused raw readback")
            seen_inodes.add(inode)
            raw = source.read_bytes()
            assert len(raw) == replicas * codec.size, (source, "incomplete raw readback")
            totals = []
            for iteration in range(replicas):
                start = iteration * codec.size
                captured = raw[start:start + codec.size]
                actual = codec.unpack(captured) if captured != reference else expected
                mismatches = 0
                for name, want, got in (("workspace", oracle.work, actual[:len(oracle.work)]),
                                         ("output", oracle.output, actual[len(oracle.work):])):
                    reported = recorded.pop((case, arm, str(iteration), name))
                    different = [i for i, (a, b) in enumerate(zip(want, got)) if a != b] if captured != reference else []
                    assert int(reported["words"]) == len(want) and int(reported["mismatches"]) == len(different)
                    fields = tuple(reported[column] for column in ("first_index", "expected", "actual"))
                    if different:
                        index = different[0]
                        assert tuple(map(int, fields)) == (index, want[index], got[index])
                    else:
                        assert fields == ("-", "-", "-")
                    mismatches += len(different)
                totals.append(mismatches)
            model = "operation_slots" if stage == "diagnostic" else "rounds"
            rows.append((stage, case, arm, model, rounding, True, meta.get("groups", 1),
                         meta.get("same_slot", "-"), meta.get("earlier_slot", "-"), meta.get("later_slot", "-"),
                         meta.get("cross_round", "-"), size, replicas, sum(count > 0 for count in totals),
                         min(totals), max(totals), sum(totals)))
    assert not recorded, (directory, "orphaned readback rows")
    return rows


def summarize_ticks(records, stage, case):
    clock = [(a * 1e6 / hz, b * 1e6 / hz, order) for hz, a, b, order in records]
    main, candidate, _ = zip(*clock)
    paired = [100 * (b / a - 1) for a, b, _ in clock]
    q1, _, q3 = quantiles(paired, n=4, method="inclusive")
    grouped = tuple(median(100 * (b / a - 1) for a, b, direction in clock if direction == order)
                    for order in ("AB", "BA"))
    stats = (median(main), median(candidate), quantiles(main, n=20, method="inclusive")[-1],
             quantiles(candidate, n=20, method="inclusive")[-1], median(paired), q1, q3, *grouped)
    return (stage, case, len(PAIR_IDS), len(clock), len(PAIR_IDS) - len(clock), *(f"{v:.3f}" for v in stats))


def verify_ticks(directory, stage):
    records = table(directory / "timing.tsv")
    if stage not in ("forward", "reverse"):
        assert not records
        return [], []
    values, invalid, seen = defaultdict(list), [], defaultdict(set)
    last_stop = {}
    for row in records:
        case = row["fixture"]
        phase, pair = int(row["pass"]), int(row["pair"])
        assert case in CASES[stage] and (phase, pair) not in seen[case]
        seen[case].add((phase, pair))
        order = "AB" if (phase + pair) % 2 == 0 else "BA"
        assert row["order"] == order
        hz, a, b = (int(row[k]) for k in ("hz", "mainline_ticks", "pr_ticks"))
        assert hz > 0
        q0, q1, q2, q3 = (int(row[k]) for k in ("first_start", "first_stop", "second_start", "second_stop"))
        assert all(0 <= q < 2**64 for q in (q0, q1, q2, q3))
        assert last_stop.get((case, phase), 0) <= q0, (directory, case, phase, pair, "overlapping clock records")
        last_stop[case, phase] = q3
        first, second, gap = q1 - q0, q3 - q2, q2 - q1
        issues = [reason for problem, reason in ((first <= 0, "first_duration_nonpositive"),
                   (second <= 0, "second_duration_nonpositive"), (gap < 0, "dispatch_overlap")) if problem]
        valid = not issues
        assert row["valid"] == str(int(valid))
        on_disk = (max(0, first), max(0, second))
        assert (a, b) == (on_disk if order == "AB" else on_disk[::-1])
        if valid:
            values[case].append((hz, a, b, order))
        else:
            baseline, candidate = (first, second) if order == "AB" else (second, first)
            invalid.append((stage, case, phase, pair, order, hz, baseline, candidate, gap, ",".join(issues)))
    assert seen.keys() == set(CASES[stage]) and all(ids == PAIR_IDS for ids in seen.values())
    return [summarize_ticks(values[case], stage, case) for case in TIMED], invalid


def receipt(directory, heap, baseline, runner, rounding, probe):
    received = [line.split(maxsplit=1) for line in (directory / "shader-inputs.sha256").read_text().splitlines()]
    assert len(received) == 3 and all(re.fullmatch(r"[0-9a-f]{64}", row[0]) for row in received)
    first = "shaders/rounding.dxil" if probe else f"shaders/{heap}/mainline.dxil"
    assert received[0] == [rounding if probe else baseline, first]
    assert received[1][1] == f"shaders/{heap}/pr.dxil" and received[2][0] == runner
    return received[1][0]


def physical_shaders(directory, baseline, candidate):
    roles = {baseline: "baseline", candidate: "candidate"}
    assert len(roles) == 2
    submissions = []
    for path in sorted((directory / "shader-dumps").glob("*.dxil")):
        h = digest(path)
        role = roles.pop(h)
        assert re.fullmatch(r"[0-9a-f]{16}", path.stem)
        submissions.append((role, path.stem, path.stat().st_size, h))
    assert not roles, (directory, "missing shader dump")
    return submissions


def stage_proof(path, stage, mode, profile):
    heap = profile.split("-")[1]
    for file, text in (("status", "0"), ("heap-size", heap), ("stage", stage), ("input-rounding", mode)):
        assert (path / file).read_text().strip() == text
    log = (path / "run.log").read_text().splitlines()
    assert [line for line in log if line.startswith("ADAPTER ")] == [
        f"ADAPTER {DEVICES[profile]} flags=0 shader_model=66 binding=3"
    ]
    if stage == "probe":
        marker = "COMPLETE calibration"
    else:
        label = "time" if stage in ("forward", "reverse") else "diagnostic" if stage == "diagnostic" else "values"
        marker = f"COMPLETE {label} fixtures={len(CASES[stage])} checked=yes"
        finished = tuple(line.split()[1] for line in log if line.startswith("FIXTURE "))
        assert finished == CASES[stage], (path, finished, CASES[stage])
    assert [line for line in log if line.startswith("COMPLETE ")] == [marker]
    start, stop = ((path / file).read_text().strip().replace(",", ".") for file in ("started", "stopped"))
    assert all(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{9}\+00:00", t) for t in (start, stop))
    assert start < stop
    return start, stop


def require_summary(path, fields, rows, keys):
    old = indexed(table(path), keys)
    computed = indexed([{k: str(v) for k, v in zip(fields, row)} for row in rows], keys)
    assert old == computed, (path, "archived summary differs")


def read_runs(directory, candidates):
    with (directory / "runs.tsv").open(newline="") as stream:
        runs = list(csv.reader(stream, delimiter="\t"))
    expected = set(product(candidates, DEVICES, STAGES, ("0",)))
    assert len(runs) == len(expected) and set(map(tuple, runs)) == expected, directory
    statuses = {(variant, f"{adapter}-{heap}", stage)
                for path in (directory / "capture").glob("*/*/*/*/status")
                for variant, adapter, heap, stage, _ in (path.relative_to(directory / "capture").parts,)}
    assert statuses == {tuple(row[:3]) for row in runs}, (directory, "capture inventory differs")
    return runs


def columns_and_results(out, intervals, all_readbacks, all_timing, all_invalid, all_dumps, counts):
    write(out / "readbacks.tsv", ("batch", "variant", "device", *READBACK_FIELDS), all_readbacks)
    write(out / "timing.tsv", ("batch", "variant", "device", *TIMING_FIELDS), all_timing)
    write(out / "invalid-timing.tsv", ("batch", "variant", "device", "stage", "fixture", "pass", "pair", "order",
                 "clock_hz", "baseline_duration_ticks", "candidate_duration_ticks", "inter_dispatch_gap_ticks", "reason"),
          all_invalid)
    write(out / "dxil-submissions.tsv", ("batch", "variant", "device", "arm",
                                         "vkd3d_hash", "dxil_bytes", "dxil_sha256"), all_dumps)
    write(out / "coverage.tsv", ("batch", "candidate_count", "launches", "nonoverlapping_readback_windows",
                 "readback_files", "readback_dispatches", "readback_words", "mismatched_words", "recorded_pairs",
                 "valid_pairs", "rejected_pairs", "physical_dxil_dumps"), [
        (batch, len(PROJECTS[batch][1]), len(windows), len(windows) - len(PROJECTS[batch][1]) * len(DEVICES),
         *counts[batch])
        for batch, windows in intervals.items()
    ])
    groups = defaultdict(list)
    to_compare = defaultdict(dict)
    median_idx = TIMING_FIELDS.index("paired_median_pct")
    for batch, variant, device, *row in all_timing:
        stage, case = row[:2]
        delta = float(row[median_idx])
        for profile in (device, device.split("-")[0]):
            groups[batch, variant, profile].append(delta)
        if variant in ("join", "ping-join"):
            to_compare[batch, device, stage, case][variant] = delta
    write(out / "candidate-medians.tsv", ("batch", "variant", "scope", "cells", "negative_cells",
                 "min_paired_median_pct", "median_of_paired_medians_pct", "max_paired_median_pct"),
          [(*key, len(v), sum(x < 0 for x in v), f"{min(v):.3f}", f"{median(v):.3f}", f"{max(v):.3f}")
           for key, v in sorted(groups.items())])
    assert all(set(row) == {"join", "ping-join"} for row in to_compare.values())
    write(out / "join-comparison.tsv", ("batch", "device", "stage", "fixture", "join_paired_median_pct",
                 "ping_join_paired_median_pct", "ping_join_minus_join_percentage_points"),
          [(*key, f"{row['join']:.3f}", f"{row['ping-join']:.3f}", f"{row['ping-join'] - row['join']:.3f}")
           for key, row in sorted(to_compare.items())])


def run(root, out):
    replay = root / "formula-mainline"
    expected = oracles(root, replay)
    from rounding import identify

    previous = table(ROOT / "base/evidence/dxil.tsv")
    incumbents = {r["heap_size"]: r["dxil_sha256"] for r in previous if r["arm"] == "pr"}
    runner = digest(replay / "formula.exe")
    rounding_shader = digest(replay / "shaders/rounding.dxil")
    all_readbacks, all_timing, all_invalid, all_dumps, launch_order = [], [], [], [], []
    intervals, counts, shaders, inode_ids = {}, {}, {}, set()
    for batch, (name, candidates) in PROJECTS.items():
        folder = root / name
        runs = read_runs(folder, candidates)
        launch_order.extend((batch, i, variant, profile, stage)
                            for i, (variant, profile, stage, _) in enumerate(runs, 1))
        intervals[batch] = []
        counters = Counter()
        for variant, profile in sorted(set((r[0], r[1]) for r in runs)):
            adapter, heap = profile.split("-")
            directory = folder / "capture" / variant / adapter / heap
            rounding = identify(directory / "probe/conversion.tsv")
            assert rounding == ("nearest" if adapter == "nvidia" else "toward-zero")
            base = incumbents[heap]
            candidate = receipt(directory / "probe", heap, base, runner, rounding_shader, True)
            assert shaders.setdefault((variant, heap), candidate) == candidate
            standard, measured, prior_raw_count = [], [], len(inode_ids)
            for stage in STAGES:
                source = directory / stage
                intervals[batch].append(stage_proof(source, stage, "nearest" if stage == "probe" else rounding, profile))
                assert receipt(source, heap, base, runner, rounding_shader, stage == "probe") == candidate
                if stage == "probe":
                    continue
                readbacks = verify_readbacks(source, stage, rounding, expected[rounding], inode_ids)
                times, invalid = verify_ticks(source, stage)
                if stage not in ("mixed-width", "split-width"):
                    standard.extend(readbacks)
                measured.extend(times)
                all_readbacks.extend((batch, variant, profile, *row) for row in readbacks)
                all_invalid.extend((batch, variant, profile, *row) for row in invalid)
                counters["dispatches"] += sum(r[12] for r in readbacks)
                counters["words"] += sum(r[11] * r[12] for r in readbacks)
                counters["wrong"] += sum(r[16] for r in readbacks)
            local = folder / "results" / variant / profile
            require_summary(local / "readback-summary.tsv", READBACK_FIELDS, standard, ("stage", "fixture", "arm"))
            require_summary(local / "timing-summary.tsv", TIMING_FIELDS, measured, ("stage", "fixture"))
            dumps = physical_shaders(directory / "values", base, candidate)
            all_dumps.extend((batch, variant, profile, *row) for row in dumps)
            all_timing.extend((batch, variant, profile, *row) for row in measured)
            counters["raw_files"] += len(inode_ids) - prior_raw_count
            counters["recorded"] += sum(r[2] for r in measured)
            counters["valid"] += sum(r[3] for r in measured)
            counters["rejected"] += sum(r[4] for r in measured)
            counters["dxil"] += len(dumps)
        counts[batch] = tuple(counters[field] for field in
                             ("raw_files", "dispatches", "words", "wrong", "recorded", "valid", "rejected", "dxil"))
    windows = sorted(window for group in intervals.values() for window in group)
    assert all(first[1] <= next_[0] for first, next_ in zip(windows, windows[1:])), "overlapping launch windows"
    out.mkdir(parents=True, exist_ok=True)
    columns_and_results(out, intervals, all_readbacks, all_timing, all_invalid, all_dumps, counts)
    write(out / "launch-order.tsv", ("batch", "ordinal", "variant", "device", "stage"), launch_order)
    write(out / "patches.tsv", ("variant", "patch_sha256"), [
        (variant, digest(root / "formula-rounds" / f"{variant}.patch")) for variant in ("join", "ping-join")
    ])
    print(f"Verified {len(windows)} stages, {len(inode_ids)} raw readback files, and {len(all_dumps)} physical DXIL dumps.")
    print(f"Recorded {sum(c[4] for c in counts.values())} GPU pairs, with {len(all_invalid)} excluded.")
    return 2 if any(c[3] for c in counts.values()) else 0


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("day", type=Path, help="root of the three replay batches")
    parser.add_argument("--out", type=Path, default=ROOT / "evidence")
    args = parser.parse_args()
    raise SystemExit(run(args.day.resolve(), args.out))
