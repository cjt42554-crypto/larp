#!/usr/bin/env python3
"""Cross-check shared-kernel and separate-binary runs, including all PCM identities."""
from collections import Counter
from pathlib import Path
import argparse
import csv
import itertools
import re
import statistics
import tempfile
import shutil

from compare import ARMS, SHAPES, PAIRS, summarize, ordering

METRICS = ("cpu_per_frame", "wall_per_frame", "cpu95", "wall95")
REFERENCE, ORIGINAL, SHARED, INTEGER, SIGN = ARMS
ORDERS = ("cpu", "forward", "reverse")


def records(path):
    with path.open() as f:
        return list(csv.DictReader(f, delimiter="\t"))


def check_pcm(folder):
    rows = records(folder / "pcm.tsv")
    assert len(rows) == 230
    seen = {}
    totals = Counter()
    changed = Counter()
    common = {}
    for r in rows:
        case, rings, who, lane = r["case"], int(r["rings"]), r["arm"], int(r["voice"])
        assert (case,rings) in SHAPES and who in ARMS
        voices = 8 if case in ("stereo-8","mono-live-8") else 1
        assert 0 <= lane < voices
        key = case, rings, lane
        samples = seen.setdefault(key, {})
        assert who not in samples
        digest = r["sha256"]
        assert re.fullmatch(r"[a-f0-9]{64}", digest)
        assert common.setdefault((case, lane, who), digest) == digest
        bad = int(who == ORIGINAL and case in ("mono-live", "mono-live-8", "stereo-midpoint"))
        assert int(r["different_from_main"]) == int(r["max_lsb"]) == bad
        assert int(r["words"]) > 0
        samples[who] = digest
        totals[who] += int(r["words"])
        changed[who] += bad
    assert set(totals) == set(ARMS) and set(totals.values()) == {29824000}
    assert changed[ORIGINAL] == 20 and sum(changed.values()) == 20
    for (case, size, voice), hashes in seen.items():
        assert set(hashes) == set(ARMS)
        for who in ARMS:
            differs = who == ORIGINAL and case in ("mono-live", "mono-live-8", "stereo-midpoint")
            assert (hashes[who] != hashes[REFERENCE]) == differs
    return seen


def check_run(folder, cpu):
    times = records(folder / "times.tsv")
    assert len(times) == 1800
    for index, row in enumerate(times):
        b, offset = divmod(index, len(SHAPES)*len(ARMS))
        i, position = divmod(offset, len(ARMS))
        place = SHAPES[(i + b*5) % len(SHAPES)]
        assert (row["case"],int(row["rings"])) == place
        assert (int(row["block"]),int(row["position"])) == (b,position)
        assert int(row["cpu"]) == cpu and int(row["rounds"]) == 6
        assert row["arm"] == ordering(b)[position]
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        shutil.copyfile(folder / "times.tsv", d / "times.tsv")
        summarize(d)
        assert (d / "deltas.tsv").read_bytes() == (folder / "deltas.tsv").read_bytes()
    ds = records(folder / "deltas.tsv")
    assert len(ds) == len(PAIRS)*len(METRICS)*len(SHAPES)
    return ds


def verify(root, dest, cpus):
    assert len(set(cpus)) == 2
    known = None
    output = []
    for order, cpu in itertools.product(ORDERS, cpus):
        p = root / f"{order}-{cpu}"
        current = check_pcm(p)
        if known is None:
            known = current
        assert known == current
        per_run = check_run(p, cpu)
        for a, b in PAIRS:
            for group, metric in itertools.product(("signal", "silence"), METRICS):
                chosen = [r for r in per_run if (r["reference"],r["candidate"],r["metric"]) ==
                          (ARMS[a], ARMS[b], metric) and
                          ((r["case"] in ("mono6", "mono60")) == (group == "silence"))]
                assert len(chosen) == (14 if group == "signal" else 4)
                vals = [float(r["median_pct"]) for r in chosen]
                output.append((order, cpu, ARMS[a], ARMS[b], group, metric, len(chosen),
                               f"{min(vals):.3f}",f"{statistics.median(vals):.4f}",f"{max(vals):.3f}",
                               sum(v < 0 for v in vals)))
    with dest.open("w", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow("layout cpu reference candidate inputs metric shapes min_pct median_pct max_pct lower".split())
        w.writerows(output)
    print("Checked 10,800 timing rows and 1,380 PCM receipts from six runs.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("output",type=Path)
    cli.add_argument("--cpus", type=int, nargs=2, default=(11, 29))
    args = cli.parse_args()
    verify(args.root, args.output, args.cpus)
