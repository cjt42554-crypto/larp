#!/usr/bin/env python3
"""Audit eight paired synthetic XMA matrices using the Python standard library."""

from argparse import ArgumentParser
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
import csv
from hashlib import file_digest
from itertools import product
import json
from math import gcd, isclose
from pathlib import Path
import re
from statistics import median

HERE = Path(__file__).resolve().parent
ARMS = {"base": "35746f06691f80007b0e9f7753aaadeacc196983",
        "head": "5857cebf8d2724876c358f0f852a1095c274a86e"}
TARGETS = {"linux": "host", "wine": "x86_64-pc-windows-gnu"}
CONDITIONS = {"normal": (16, 12, 400), "busy": (96, 4, 300)}
PAIR_ROUNDS = 6
ACTIVE_CASES = ("balanced", "even", "odd")
FRAME = re.compile(r"FRAME slot=(\d+) worker=(\d+) start_ns=(\d+) decode_to_ring_ns=(\d+)")
WITNESS = (
    "frame_worker_0", "frame_worker_1", "frame_start_gcd_ns", "frame_duration_gcd_ns",
    "frame_duration_zero_count", "cross_worker_overlaps", "p50_less", "p50_equal_or_less",
    "p95_less", "p95_equal_or_less",
)
LATENCY_FIELDS = ("samples", "decode_to_ring_p50_ns", "decode_to_ring_p95_ns")
DIMENSIONS = ("platform", "condition", "kind")
CORE_FIELDS = (
    "round", "pair_position", "case", "arm", "commit", "target", "scenario", "workers", "voices",
    "contexts", "ring", "batch", "ticks", "nominal_period_ns", "period_overridden", "latency_hooks",
    "rate_hz", "audio_lock", "requested_win_priority", "wall_ns", "process_cpu_ns", "process_cpu_pct",
    "rss_before_bytes", "rss_after_bytes", "lifetime_peak_rss_before_bytes", "lifetime_peak_rss_after_bytes",
    "preflight_pcm_bytes_per_voice", "demand", "delivered", "missing", "slot_underruns", "underrun_ticks",
    "dispatch_late_p50_ns", "dispatch_late_p95_ns", "dispatch_late_max_ns", "dispatch_late_at_least_period",
)
EXPORT_FIELDS = (*DIMENSIONS, *CORE_FIELDS, *LATENCY_FIELDS, *WITNESS)
AGGREGATES = ("resources.tsv", "latency.tsv", "delivery.tsv", "clocks.tsv", "coverage.tsv")


class AuditError(Exception):
    pass


def read_table(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def write_table(path, headings, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(headings)
        writer.writerows(rows)


def require(value, explanation):
    if not value:
        raise AuditError(explanation)


def quantile(values, pct):
    rank = (pct * len(values) + 99) // 100
    return values[rank - 1] if rank else None


def schedule(condition, kind):
    cases = ("idle", *ACTIVE_CASES) if (condition, kind) == ("normal", "plain") else ACTIVE_CASES
    for round_no in range(1, PAIR_ROUNDS + 1):
        order = tuple(ARMS) if round_no % 2 else tuple(reversed(ARMS))
        for case in cases:
            yield from ((round_no, i, case, arm) for i, arm in enumerate(order, 1))


def integer(row, name):
    return int(row[name])


def owner(arm, slot):
    return (slot % 2) if arm == "head" else 0


def check_trial(row, platform, condition, kind, expected):
    _, _, case, arm = expected
    require(set(CORE_FIELDS) <= row.keys() <= set(EXPORT_FIELDS), "unexpected trial fields")
    key = (integer(row, "round"), integer(row, "pair_position"), row["case"], row["arm"])
    require(key == expected, "disordered or missing paired trial")
    require(row["commit"] == ARMS[arm] and row["target"] == TARGETS[platform]
            and row["scenario"] == case, "run identity mismatch")
    require(row["latency_hooks"] == str(kind == "latency").lower(), "build kind mismatch")
    voices, ring, ticks = CONDITIONS[condition]
    require(tuple(integer(row, k) for k in ("voices", "contexts", "ring", "batch", "ticks",
                                          "nominal_period_ns", "rate_hz", "requested_win_priority"))
            == (voices, 2 * voices, ring, 4, ticks, 10_666_666, 48_000, 1), "unexpected workload")
    require(row["period_overridden"] == row["audio_lock"] == "false", "period or lock settings changed")
    require(integer(row, "workers") == (2 if arm == "head" else 1), "worker count mismatch")
    require(integer(row, "preflight_pcm_bytes_per_voice") == min(ring, 8) * 256, "PCM preflight width mismatch")
    wall, cpu = (integer(row, k) for k in ("wall_ns", "process_cpu_ns"))
    require(wall >= (ticks * 4 * 128 * 10**9) // 48_000 and cpu >= 0, "invalid wall or CPU time")
    require(isclose(float(row["process_cpu_pct"]), 100 * cpu / wall, rel_tol=0, abs_tol=0.00000051),
            "process CPU share mismatch")
    for end in ("before", "after"):
        require(0 < integer(row, f"rss_{end}_bytes") <= integer(row, f"lifetime_peak_rss_{end}_bytes"),
                "invalid RSS or sampled lifetime peak")
    demand, delivered, missing, requests_short, ticks_short = (
        integer(row, k) for k in ("demand", "delivered", "missing", "slot_underruns", "underrun_ticks")
    )
    require(demand == (0 if case == "idle" else voices * ticks * 4), "demand mismatch")
    require(0 <= delivered <= demand and delivered + missing == demand, "delivery mismatch")
    require(0 <= ticks_short <= min(ticks, requests_short) and 0 <= requests_short <= min(voices * ticks, missing),
            "invalid shortage counts")
    lateness = tuple(row[f"dispatch_late_{p}_ns"] for p in ("p50", "p95", "max"))
    long_wakes = integer(row, "dispatch_late_at_least_period")
    if case == "idle":
        require(lateness == ("NA",) * 3 and long_wakes == 0, "idle has dispatch timestamps")
    else:
        p50, p95, upper = map(int, lateness)
        require(0 <= p50 <= p95 <= upper and 0 <= long_wakes <= ticks
                and (upper >= 10_666_666) == (long_wakes > 0), "invalid dispatch lateness")
    if kind == "latency":
        require(integer(row, "samples") > 0 and
                0 <= integer(row, LATENCY_FIELDS[1]) <= integer(row, LATENCY_FIELDS[2]), "invalid latency summary")
    else:
        require(all(row.get(k, "NA") == "NA" for k in LATENCY_FIELDS), "latency summary for a plain case")


def fields(line):
    record, *parts = line.split()
    parsed = dict(part.split("=", 1) for part in parts)
    require(len(parsed) == len(parts), "duplicate raw record field")
    return record, parsed


def cross_overlaps(a, b):
    i = j = total = 0
    while i < len(a) and j < len(b):
        s0, t0 = a[i]
        s1, t1 = b[j]
        total += max(s0, s1) < min(t0, t1)
        if t0 <= t1:
            i += 1
        else:
            j += 1
    return total


def measure_frames(events, slots, totals, slot_rows, row, voices):
    wall = integer(row, "wall_ns")
    expected_owner = {slot: owner(row["arm"], slot) for slot in slots}
    require(set(events) == set(slot_rows) == set(slots), "slot or FRAME coverage mismatch")
    sequences = {0: [], 1: []}
    all_values, start_step, duration_step = [], 0, 0
    for slot, samples in events.items():
        who = expected_owner[slot]
        values = sorted(elapsed for _, elapsed, _ in samples)
        measured = slot_rows[slot]
        require((integer(measured, "worker"), integer(measured, "samples")) == (who, len(values)),
                "slot worker or FRAME count mismatch")
        require(len(values) <= integer(voices[slot], "good_frames_total"), "too many in-phase samples")
        for pct in (50, 95):
            require(int(measured[f"decode_to_ring_p{pct}_ns"]) == quantile(values, pct),
                    "slot nearest-rank percentile differs")
        last = 0
        for start, elapsed, thread in samples:
            stop = start + elapsed
            require(thread == who and last <= start <= stop <= wall, "misrouted or out-of-phase FRAME")
            sequences[thread].append((start, stop))
            start_step = gcd(start_step, start)
            duration_step = gcd(duration_step, elapsed)
            last = stop
        all_values.extend(values)
    all_values.sort()
    for seq in sequences.values():
        seq.sort()
        require(all(a[1] <= b[0] for a, b in zip(seq, seq[1:])), "overlapping FRAME intervals on one worker")
    require(integer(totals, "samples") == len(all_values), "phase FRAME count mismatch")
    witness = [len(sequences[0]), len(sequences[1]), start_step, duration_step, bisect_right(all_values, 0),
               cross_overlaps(sequences[0], sequences[1])]
    for pct in (50, 95):
        wanted = quantile(all_values, pct)
        require(int(totals[f"decode_to_ring_p{pct}_ns"]) == wanted, "phase nearest-rank percentile differs")
        witness.extend((bisect_left(all_values, wanted), bisect_right(all_values, wanted)))
    return dict(zip(WITNESS, map(str, witness)))


def raw_trial(path, row, build_kind):
    groups, samples = defaultdict(list), defaultdict(list)
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.startswith("FRAME "):
                match = FRAME.fullmatch(line.rstrip("\r\n"))
                require(match is not None, "malformed FRAME")
                slot, worker, start, elapsed = map(int, match.groups())
                samples[slot].append((start, elapsed, worker))
            elif line.strip():
                kind, record = fields(line)
                require(kind in ("RUN", "PHASE", "VOICE", "LATENCY", "LATENCY_SLOT"), "unexpected raw record")
                groups[kind].append(record)
    require(len(groups["RUN"]) == len(groups["PHASE"]) == 1, "missing or duplicate run phase")
    run, phase = groups["RUN"][0], groups["PHASE"][0]
    frozen = run | phase
    latency = build_kind == "latency"
    if latency:
        require(len(groups["LATENCY"]) == 1, "missing or duplicate latency summary")
        frozen |= groups["LATENCY"][0]
    else:
        require(not samples and not groups["LATENCY_SLOT"] and not groups["LATENCY"], "instrumented plain run")
    require(frozen == {k: v for k, v in row.items() if k not in ("round", "pair_position", "case")},
            "archived summary differs from run output")

    case = row["case"]
    ticks, batch, ring = (integer(run, k) for k in ("ticks", "batch", "ring"))
    step = 2 if case in ("even", "odd") else 1
    slots = [step * i + (case == "odd") for i in range(integer(run, "voices"))]
    voices = {integer(voice, "slot"): voice for voice in groups["VOICE"]}
    require(len(voices) == len(groups["VOICE"]) and set(voices) == set(slots), "VOICE slot mismatch")
    wanted = 0 if case == "idle" else ticks * batch
    for voice in voices.values():
        demand, delivered, missing, published, left, good, misses, empties, minimum, deficit = (
            integer(voice, k) for k in ("demand", "delivered", "missing", "published_total",
                                       "ring_blocks_after_phase", "good_frames_total", "underruns", "empty_ticks",
                                       "min_available_observed", "max_deficit")
        )
        require(demand == wanted == delivered + missing and 0 <= delivered <= wanted, "VOICE demand mismatch")
        require(0 <= left <= ring and published == delivered + left and good == (published + 3) // 4,
                "ring publication mismatch")
        require(0 <= empties <= misses <= min(ticks, missing) and 0 <= minimum <= ring and 0 <= deficit <= batch,
                "invalid VOICE shortage data")
        if case != "idle":
            require(deficit == batch - min(minimum, batch), "VOICE maximum deficit differs")
    for k in ("demand", "delivered", "missing"):
        require(sum(integer(v, k) for v in voices.values()) == integer(phase, k), "VOICE phase total mismatch")
    misses = [integer(v, "underruns") for v in voices.values()]
    require(sum(misses) == integer(phase, "slot_underruns")
            and max(misses) <= integer(phase, "underrun_ticks"), "VOICE underrun total mismatch")
    if not latency:
        return dict.fromkeys(WITNESS, "NA")
    recorded = {integer(s, "slot"): s for s in groups["LATENCY_SLOT"]}
    require(len(recorded) == len(groups["LATENCY_SLOT"]), "duplicate LATENCY_SLOT")
    return measure_frames(samples, slots, groups["LATENCY"][0], recorded, row, voices)


def check_witness(row):
    values = [row[k] for k in WITNESS]
    if all(v == "NA" for v in values):
        return
    require(row["kind"] == "latency" and all(v.isdecimal() for v in values), "invalid FRAME witnesses")
    w0, w1, start_step, duration_step, zeros, overlaps, p50_lo, p50_hi, p95_lo, p95_hi = map(int, values)
    count = integer(row, "samples")
    require(w0 + w1 == count and min(start_step, duration_step) > 0 and 0 <= zeros <= count, "invalid FRAME count")
    if row["arm"] == "base" or row["case"] == "even":
        require(w0 == count and w1 == 0, "worker 0 must own these frames")
    elif row["case"] == "odd":
        require(w1 == count and w0 == 0, "worker 1 must own these frames")
    else:
        require(min(w0, w1) > 0, "both workers must appear in the balanced head")
    require(0 <= overlaps <= (count - 1 if min(w0, w1) else 0), "invalid overlap count")
    for pct, lo, hi in ((50, p50_lo, p50_hi), (95, p95_lo, p95_hi)):
        require(0 <= lo < (count * pct + 99) // 100 <= hi <= count, "invalid nearest-rank witness")
        require(integer(row, f"decode_to_ring_p{pct}_ns") % duration_step == 0, "percentile off recorded tick grid")


def from_matrices(root, include_raw):
    trial_rows = []
    for platform, condition, kind in product(TARGETS, CONDITIONS, ("plain", "latency")):
        relative = f"{platform}-{condition}-{kind}"
        directory = root / relative
        rows = read_table(directory / "summary.tsv")
        expected = tuple(schedule(condition, kind))
        require(len(expected) == len(rows), f"{relative} has incomplete pairing")
        if include_raw:
            logs = {f"{n:02d}-{case}-{arm}.log" for n, _, case, arm in expected}
            require({f.name for f in directory.glob("*.log")} == logs, f"{relative} has wrong raw log coverage")
        for row, (n, pos, case, arm) in zip(rows, expected):
            try:
                check_trial(row, platform, condition, kind, (n, pos, case, arm))
                witness = raw_trial(directory / f"{n:02d}-{case}-{arm}.log", row, kind) if include_raw else dict.fromkeys(WITNESS, "NA")
                enriched = dict(zip(DIMENSIONS, (platform, condition, kind))) | row | witness
                check_witness(enriched)
                trial_rows.append(enriched)
            except (AuditError, KeyError, ValueError, OSError) as error:
                detail = error if isinstance(error, AuditError) else type(error).__name__
                raise SystemExit(f"{relative} round {n} {case} {arm}: {detail}") from None
    return trial_rows


def from_export(path):
    trial_rows = read_table(path)
    local = defaultdict(list)
    for row in trial_rows:
        local[tuple(row[key] for key in DIMENSIONS)].append(row)
    matrix = tuple(product(TARGETS, CONDITIONS, ("plain", "latency")))
    require(set(matrix) == set(local), "incomplete trial export")
    for dimensions in matrix:
        platform, condition, kind = dimensions
        expected = tuple(schedule(condition, kind))
        require(len(local[dimensions]) == len(expected), "incomplete paired trial export")
        for row, identity in zip(local[dimensions], expected):
            check_trial(row, platform, condition, kind, identity)
            check_witness(row)
    return trial_rows


def sha256(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def verify_builds(root):
    stable = {}
    rows = []
    for platform, kind, arm in product(TARGETS, ("plain", "latency"), ARMS):
        target = TARGETS[platform]
        stem = f"{arm}-{kind}-{target}"
        try:
            item = json.loads((root / "bin" / f"{stem}.json").read_text())
            require((item["arm"], item["commit"], item["build_target"], item["latency_hooks"])
                    == (arm, ARMS[arm], target, kind == "latency"), "build identity mismatch")
            binary = root / "bin" / (stem + (".exe" if platform == "wine" else ""))
            actual = sha256(binary)
            require(actual == item["binary_sha256"], "binary SHA-256 differs")
            fixture = sha256(root / "kit" / "active-mono.hex")
            require(fixture == item["fixture_sha256"], "fixture SHA-256 differs")
            sources = ("build.py", "probe.rs", "metrics.rs", "timing.rs") if kind == "latency" else ("build.py", "probe.rs", "metrics.rs")
            require(item["probe_sha256"] == {name: sha256(root / "kit" / name) for name in sources},
                    "kit source SHA-256 differs")
            audio = item["upstream_audio_sha256"]
            require(re.fullmatch(r"[0-9a-f]{64}", audio) and stable.setdefault(arm, audio) == audio,
                    "audio SHA-256 inconsistent across builds")
            rows.append((platform, kind, arm, ARMS[arm], actual, fixture, audio))
        except (AuditError, OSError, ValueError, KeyError) as error:
            detail = error if isinstance(error, AuditError) else type(error).__name__
            raise SystemExit(f"{platform} {kind} {arm}: {detail}") from None
    return rows


def milliscale(n):
    return f"{n:.3f}"


def series(row_pairs, key):
    return ([integer(base, key) for base, _ in row_pairs], [integer(head, key) for _, head in row_pairs])


def med_pair(row_pairs, key, unit):
    base, head = series(row_pairs, key)
    delta = [b - a for a, b in zip(base, head)]
    ratio = median(100 * (b / a - 1) for a, b in zip(base, head)) if all(base) else None
    return (*(milliscale(v / unit) for v in (median(base), median(head), median(delta), min(delta), max(delta))),
            f"{ratio:.3f}" if ratio is not None else "NA")


def sum_arms(row_pairs, key):
    return tuple(sum(data) for data in series(row_pairs, key))


def raw_derived_sums(row_pairs, field):
    base, head = zip(*row_pairs)
    return tuple(sum(integer(row, field) for row in arm) if all(row[field] != "NA" for row in arm) else "NA"
                 for arm in (base, head))


def write_stats(folder, records):
    folder.mkdir(parents=True, exist_ok=True)
    write_table(folder / "trials.tsv", EXPORT_FIELDS,
                (tuple(row.get(k, "NA") for k in EXPORT_FIELDS) for row in records))
    pairs = defaultdict(dict)
    for trial in records:
        group = tuple(trial[k] for k in (*DIMENSIONS, "case"))
        slot = (integer(trial, "round"), trial["arm"])
        require(slot not in pairs[group], "duplicate paired slot")
        pairs[group][slot] = trial
    resource, timing, delivery, counts = [], [], [], []
    for group, by_trial in pairs.items():
        platform, condition, kind, case = group
        ordered = [(by_trial[n, "base"], by_trial[n, "head"]) for n in range(1, PAIR_ROUNDS + 1)]
        prefix = (platform, condition, case, len(ordered))
        cpu = med_pair(ordered, "process_cpu_ns", 10**6)
        share = tuple(milliscale(median(float(row["process_cpu_pct"]) for row in arm)) for arm in zip(*ordered))
        memory = ("rss_before_bytes", "rss_after_bytes", "lifetime_peak_rss_before_bytes", "lifetime_peak_rss_after_bytes")
        rss = tuple(value for key in memory for value in med_pair(ordered, key, 2**20)[:3])
        resource.append((*prefix, kind, *cpu, *share, *rss))
        if kind == "latency":
            timing.append((*prefix, *sum_arms(ordered, "samples"),
                           *med_pair(ordered, "decode_to_ring_p50_ns", 1000),
                           *med_pair(ordered, "decode_to_ring_p95_ns", 1000),
                           *raw_derived_sums(ordered, "frame_worker_0"), *raw_derived_sums(ordered, "frame_worker_1"),
                           *raw_derived_sums(ordered, "cross_worker_overlaps")))
        delivery.append((*prefix, kind, *sum_arms(ordered, "demand"), *sum_arms(ordered, "delivered"),
                         *sum_arms(ordered, "missing"), *sum_arms(ordered, "slot_underruns"),
                         *sum_arms(ordered, "underrun_ticks"), *sum_arms(ordered, "dispatch_late_at_least_period")))
    clocks = []
    for platform in TARGETS:
        selected = [r for r in records if r["platform"] == platform]
        events = [r for r in selected if r["kind"] == "latency"]
        for condition, kind in product(CONDITIONS, ("plain", "latency")):
            rows = [r for r in selected if (r["condition"], r["kind"]) == (condition, kind)]
            first_counts = Counter(r["arm"] for r in rows if r["pair_position"] == "1")
            counts.append((platform, condition, kind, len(rows), len(rows) // 2,
                           first_counts["base"], first_counts["head"],
                           sum(integer(r, "samples") for r in rows) if kind == "latency" else 0))
        observed = all(r["frame_duration_gcd_ns"] != "NA" for r in events)
        clocks.append((platform, len(selected), gcd(*(integer(r, "process_cpu_ns") for r in selected)),
                       sum(integer(r, "process_cpu_ns") == 0 for r in selected),
                       sum(integer(r, "lifetime_peak_rss_after_bytes") < integer(r, "lifetime_peak_rss_before_bytes")
                           for r in selected),
                       gcd(*(integer(r, "frame_start_gcd_ns") for r in events)) if observed else "NA",
                       gcd(*(integer(r, "frame_duration_gcd_ns") for r in events)) if observed else "NA",
                       sum(integer(r, "frame_duration_zero_count") for r in events) if observed else "NA"))

    categories = ("platform", "condition", "case", "pairs")
    med = ("base", "head", "paired_delta", "paired_delta_min", "paired_delta_max", "paired_change_pct")
    def med_names(metric, unit):
        return tuple(f"{tag}_{metric}" + ("" if tag.endswith("_pct") else f"_{unit}") for tag in med)
    write_table(folder / "resources.tsv", (*categories, "kind", *med_names("cpu", "ms"), "base_cpu_share_pct",
                 "head_cpu_share_pct", "base_rss_before_mib", "head_rss_before_mib", "paired_delta_rss_before_mib",
                 "base_rss_after_mib", "head_rss_after_mib", "paired_delta_rss_after_mib", "base_peak_before_mib",
                 "head_peak_before_mib", "paired_delta_peak_before_mib", "base_peak_after_mib",
                 "head_peak_after_mib", "paired_delta_peak_after_mib"), resource)
    write_table(folder / "latency.tsv", (*categories, "base_frames", "head_frames",
                 *med_names("p50", "us"), *med_names("p95", "us"), "base_worker0_frames", "head_worker0_frames",
                 "base_worker1_frames", "head_worker1_frames", "base_cross_worker_overlaps",
                 "head_cross_worker_overlaps"), timing)
    write_table(folder / "delivery.tsv", (*categories, "kind", *(f"{arm}_{metric}" for metric in
                 ("demand_blocks", "delivered_blocks", "missing_blocks", "slot_shortfalls", "ticks_with_shortfall",
                  "dispatches_at_least_one_period_late") for arm in ARMS)), delivery)
    write_table(folder / "clocks.tsv", ("platform", "runs", "process_cpu_value_gcd_ns", "zero_cpu_observations",
                 "reported_lifetime_peak_decreases", "frame_start_value_gcd_ns", "frame_duration_value_gcd_ns",
                 "zero_frame_durations"), clocks)
    write_table(folder / "coverage.tsv", (*DIMENSIONS, "runs", "pairs", "base_first_pairs", "head_first_pairs",
                 "frame_samples"), counts)


def main():
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    raw = commands.add_parser("raw", help="replay the eight matrices and hash-check their build inputs")
    raw.add_argument("root", type=Path)
    raw.add_argument("--out", type=Path, default=HERE / "evidence")
    summaries = commands.add_parser("summaries", help="audit an exported trial table or eight summary.tsv files")
    summaries.add_argument("root", type=Path)
    summaries.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    archived = {}
    if args.mode == "raw":
        trials = from_matrices(args.root, True)
        builds = verify_builds(args.root)
    else:
        table = args.root if args.root.is_file() else args.root / "trials.tsv"
        trials = from_export(table) if table.is_file() else from_matrices(args.root, False)
        if table.is_file():
            archived = {name: (table.parent / name).read_bytes()
                        for name in AGGREGATES if (table.parent / name).is_file()}
        builds = []
    write_stats(args.out, trials)
    for name, previous in archived.items():
        require((args.out / name).read_bytes() == previous, f"archived {name} differs from trial statistics")
    if builds:
        write_table(args.out / "build-sha256.tsv", ("platform", "kind", "arm", "commit", "binary_sha256",
                                                   "fixture_sha256", "receipt_audio_sha256"), builds)
    print(f"Checked {len(trials)} runs and {len(trials) // 2} pairs in {args.mode} mode.")


if __name__ == "__main__":
    try:
        main()
    except (AuditError, KeyError, ValueError, OSError) as error:
        detail = error if isinstance(error, AuditError) else type(error).__name__
        raise SystemExit(f"Audit failed: {detail}") from None
