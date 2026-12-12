#!/usr/bin/env python3
"""Extract the instrumented Wine event and independently validate the new confirmation logs."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import csv
import gzip
from hashlib import sha256
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT / "refill-audit"), str(ROOT / "kit")]
import matrix
import raw_audit

EVENT = "06-even-4x4-head.log.gz"
PERIOD = 10_666_666
SLOTS = range(0, 192, 2)


def records(path):
    with path.open() as f:
        return list(csv.DictReader(f, delimiter="\t"))


def extract(log, out):
    released = {}
    published = {}
    by_slot = {}
    per_tick = Counter()
    with gzip.open(log, "rt") as f:
        for row in f:
            name, *tokens = row.split()
            v = dict(token.split("=", 1) for token in tokens)
            if name == "RUN":
                assert v["workers"] == "2" and v["scenario"] == "even" and v["arm"] == "head"
                assert v["commit"] == matrix.ARMS["head"] and int(v["nominal_period_ns"]) == PERIOD
                assert int(v["ticks"]) == 300 and int(v["voices"]) == 96 and v["ring"] == v["batch"] == "4"
            if name == "PHASE":
                assert int(v["underrun_ticks"]) == 1 and int(v["dispatch_late_max_ns"]) == 155000
                assert int(v["missing"]) == 366 and int(v["slot_underruns"]) == 96
            if name == "VOICE":
                slot = int(v["slot"])
                assert slot not in by_slot and int(v["underruns"]) == 1
                by_slot[slot] = int(v["missing"])
            if name == "RELEASE":
                slot, ns, accepted = [int(v[k]) for k in ("slot", "at_ns", "accepted")]
                tick = (ns + PERIOD // 2) // PERIOD
                assert abs(ns - tick * PERIOD) < PERIOD // 4 and 1 <= tick <= 300
                assert (tick, slot) not in released
                released[tick, slot] = ns, accepted
                per_tick[tick] += accepted
            if name == "PUBLICATION":
                assert v["worker"] == "0"
                slot, seq, ns = [int(v[k]) for k in ("slot", "seq", "at_ns")]
                assert (slot, seq) not in published
                published[slot, seq] = ns
    assert set(by_slot) == set(SLOTS)
    assert per_tick == Counter({i: (18 if i == 204 else 384) for i in range(1,301)})
    assert len(published) == sum(per_tick.values()) + 96 * 4
    with out.open("w", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(("slot","tick203_ns","publish813_ns","publish814_ns","publish815_ns","publish816_ns",
                    "tick204_accepted_ns","tick204_accepted","tick204_missing","tick205_ns","tick205_accepted"))
        for slot in SLOTS:
            before, before_count = released[203, slot]
            after, after_count = released[205, slot]
            assert before_count == after_count == 4
            at, accepted = released.get((204,slot), ("NA",0))
            assert accepted + by_slot[slot] == 4
            w.writerow((slot, before, *(published[slot,i] for i in range(813,817)),
                        at, accepted, by_slot[slot], after, after_count))
    ordered = sorted((ns, slot, seq) for (slot,seq),ns in published.items())
    i = ordered.index((2165514900,54,813))
    assert ordered[i+1] == (2179036900,56,813)
    print("Verified 115,218 publications, including the adjacent times around the 13.522 ms gap.")


def audit_trial(job):
    file, r = job
    if file.suffix == ".gz":
        result = raw_audit.check_one((file.parent, r))
        assert result["missing"] == "0"
        count = result["publications"]
    else:
        actual = matrix.verify(file.read_text(), r["arm"], False)
        assert {k:r[k] for k in actual} == actual
        count = "NA"
    return (file.parent.name,file.name,sha256(file.read_bytes()).hexdigest(),r["delivered"],count)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("series", type=Path)
    args.add_argument("out", type=Path)
    opt = args.parse_args()
    opt.out.mkdir()
    event = opt.series / "wine-refill-busy" / EVENT
    extract(event, opt.out / "tick-204.tsv")
    jobs = []
    for part in ("first", "second"):
        for kind in ("plain", "refill"):
            directory = opt.series / "confirm" / f"{part}-{kind}"
            rows = records(directory / "summary.tsv")
            assert len(rows) == 16
            for row in rows:
                file = directory / f"{int(row['round']):02d}-{row['case']}-{row['arm']}.log"
                jobs.append((file.with_suffix(".log.gz") if kind == "refill" else file, row))
    with (opt.out / "confirmation.tsv").open("w", newline="") as f, ProcessPoolExecutor(3) as pool:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(("series","filename","log_sha256","delivered","publications"))
        w.writerows(pool.map(audit_trial, jobs))
    print("Verified 32 ordinary and 32 refill confirmation records.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with Python assertions enabled")
    main()
