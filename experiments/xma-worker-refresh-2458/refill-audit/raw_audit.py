#!/usr/bin/env python3
"""Validate the local compressed records independently of the probe's parser."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import gzip
from pathlib import Path


def fields(tokens):
    return dict(word.split("=", 1) for word in tokens)


def ints(tokens):
    return [int(word[word.index("=") + 1:]) for word in tokens]


def rank(values, pct):
    return str(sorted(values)[(len(values) * pct + 99) // 100 - 1]) if values else "NA"


def validate_slot(publications, releases, voice, stats, row):
    ring, batch, wall = (int(row[k]) for k in ("ring", "batch", "wall_ns"))
    active = row["active"] == "true"
    assert len(publications) >= ring and publications[ring - 1] <= 0
    assert publications == sorted(publications)
    tail = [t - wall for t in publications if t > wall]
    first, last = [], []
    accepted = partial = first_tail = last_tail = 0
    previous = 0
    for expected, release in enumerate(releases, 1):
        number, at, read, write, writable, count, first_id, last_id, f_ns, l_ns = release
        assert number == expected and previous <= at <= wall
        previous = at
        assert read == accepted % ring and 0 <= write < ring and writable in (0, 1)
        if writable:
            available = (write - read) % ring
        else:
            assert write == read
            available = ring
        assert count == min(batch, available) > 0
        assert first_id == ring + accepted + 1 and last_id == first_id + count - 1
        accepted += count
        partial += count < batch
        if not active:
            assert f_ns == l_ns == "NA"
            continue
        first_at, last_at = publications[first_id - 1], publications[last_id - 1]
        assert 0 <= first_at - at <= last_at - at
        assert int(f_ns) == first_at - at and int(l_ns) == last_at - at
        first.append(first_at - at)
        last.append(last_at - at)
        first_tail += first_at > wall
        last_tail += last_at > wall
    assert len(publications) == ring + (accepted if active else 0)
    assert accepted == int(voice["delivered"])
    assert int(voice["published_total"]) == len(publications)
    assert int(voice["ring_blocks_after_phase"]) == len(publications) - accepted
    assert int(voice["demand"]) == int(row["ticks"]) * batch == accepted + int(voice["missing"])
    assert len(releases) + int(voice["empty_ticks"]) == int(row["ticks"])
    assert partial + int(voice["empty_ticks"]) == int(voice["underruns"])
    wanted = {
        "accepted_requests": len(releases), "partial_requests": partial,
        "paired_requests": len(first), "unpaired_requests": len(releases) - len(first),
        "accepted_blocks": accepted, "paired_blocks": accepted if active else 0,
        "unpaired_blocks": 0 if active else accepted, "tail_published_blocks": len(tail),
        "first_in_tail": first_tail, "last_in_tail": last_tail,
        "tail_last_publish_ns": max(tail, default=0),
    }
    for key, value in wanted.items():
        assert int(stats[key]) == value, (key, stats[key], value)
    for pct in (50, 95):
        assert stats[f"first_p{pct}_ns"] == rank(first, pct)
        assert stats[f"last_p{pct}_ns"] == rank(last, pct)
    return first, last, wanted


def check_one(job):
    source, row = job
    path = Path(source) / f"{int(row['round']):02d}-{row['case']}-{row['arm']}.log.gz"
    ring, voices = int(row["ring"]), int(row["voices"])
    all_first, all_last, totals = [], [], {}
    counters = dict(publications=0, releases=0, publication_off_100ns=0, release_off_100ns=0)
    resolved, run_rows, voice_rows = set(), set(), {}
    publications, releases = [], []
    expected_worker = lambda slot: slot % 2 if row["arm"] == "head" else 0
    current_slot = None
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            kind, *tokens = line.split()
            if kind == "PUBLICATION":
                slot, owner, seq, block, at = ints(tokens)
                if current_slot is None:
                    current_slot = slot
                assert current_slot == slot and not releases
                assert owner == expected_worker(slot) and seq == len(publications) + 1
                assert block == (seq - 1) % ring
                publications.append(at)
                counters["publications"] += 1
                counters["publication_off_100ns"] += at % 100 != 0
                continue
            if kind == "RELEASE":
                slot, *parts = ints(tokens[:-2])
                assert current_slot == slot and publications
                releases.append((*parts, *(word.split("=", 1)[1] for word in tokens[-2:])))
                counters["releases"] += 1
                counters["release_off_100ns"] += parts[1] % 100 != 0
                continue
            record = fields(tokens)
            if kind == "REFILL_SLOT":
                slot = int(record["slot"])
                assert current_slot == slot and slot not in resolved
                first, last, expected = validate_slot(publications, releases, voice_rows[slot], record, row)
                all_first.extend(first)
                all_last.extend(last)
                for key, value in expected.items():
                    totals[key] = max(totals.get(key, 0), value) if key == "tail_last_publish_ns" else totals.get(key, 0) + value
                resolved.add(slot)
                current_slot = None
                publications.clear()
                releases.clear()
            elif kind == "VOICE":
                slot = int(record["slot"])
                assert slot not in voice_rows
                voice_rows[slot] = record
            else:
                assert kind in ("RUN", "PHASE", "REFILL") and kind not in run_rows
                assert all(row[key] == value for key, value in record.items())
                run_rows.add(kind)

    assert run_rows == {"RUN", "PHASE", "REFILL"}
    assert not publications and not releases
    step = 2 if row["scenario"] in ("even", "odd") else 1
    assert resolved == set(voice_rows) == {n * step + (row["scenario"] == "odd") for n in range(voices)}
    assert len(all_first) == len(all_last) == int(row["paired_requests"])
    for key, value in totals.items():
        assert int(row[key]) == value
    for key in ("demand", "delivered", "missing"):
        assert sum(int(voice[key]) for voice in voice_rows.values()) == int(row[key])
    for pct in (50, 95):
        assert row[f"first_p{pct}_ns"] == rank(all_first, pct)
        assert row[f"last_p{pct}_ns"] == rank(all_last, pct)
    return dict(dataset=Path(source).name, case=row["case"], round=row["round"], arm=row["arm"],
                paired_requests=len(all_first), missing=row["missing"], late_ge_period=row["dispatch_late_at_least_period"],
                tail_blocks=totals["tail_published_blocks"], **counters)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    jobs = []
    for dataset in sorted(args.source.glob("*-refill-*")):
        summary = dataset / "summary.tsv"
        if summary.is_file():
            with summary.open(newline="", encoding="utf-8") as handle:
                jobs.extend((str(dataset), row) for row in csv.DictReader(handle, delimiter="\t"))
    assert len(jobs) == 260
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(max_workers=3) as pool, args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = None
        for index, result in enumerate(pool.map(check_one, jobs), 1):
            if writer is None:
                writer = csv.DictWriter(handle, fieldnames=result, delimiter="\t", lineterminator="\n")
                writer.writeheader()
            writer.writerow(result)
            if index % 36 == 0 or index == len(jobs):
                print(f"{index}/{len(jobs)} compressed logs validated", flush=True)


if __name__ == "__main__":
    main()
