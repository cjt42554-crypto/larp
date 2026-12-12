#!/usr/bin/env python3
"""Check the captured HLE output against an independent PCM rounding oracle."""

import argparse
import csv
from pathlib import Path
import math
import struct

ARMS = ("145c1169", "06e452d9", "f21a0d60", "buffered", "4649-exact-pcm")


def f32_word(word):
    return struct.unpack(">f", bytes.fromhex(word))[0]


def oracle(scaled):
    magnitude = abs(scaled)
    lower = int(magnitude)
    rounded = lower + (magnitude - lower >= 0.5)
    return clamp(-rounded if scaled < 0.0 else rounded)


def clamp(sample):
    return max(-32768, min(32767, sample))


def arm_result(arm, mode, folder, expected_rc):
    path = folder / arm / f"{mode}.tsv"
    with path.open() as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    assert len(rows) == 4096, path
    worker_modes = {int(row["worker_rc"]) for row in rows}
    assert len(worker_modes) == 1
    worker_mode = worker_modes.pop()
    assert 0 <= worker_mode <= 3
    if expected_rc == "inherited":
        assert worker_mode == mode
    for index, row in enumerate(rows):
        slot, offset = divmod(index, 2048)
        frame, lane = divmod(offset, 1024)
        assert (int(row["voice"]), int(row["frame"]), int(row["lane"])) == (slot, frame + 1, lane)
        assert int(row["caller_rc"]) == (mode + slot) % 4
    paired = [(row["float_bits"], int(row["pcm"])) for row in rows]
    assert paired[:2048] == paired[2048:]
    assert any(sample != 0 for _, sample in paired)
    counters = dict(mismatches=0, non_ties=0, peak_lsb=0, cvtps_model_differences=0, clipped=0)
    alternatives = round, math.floor, math.ceil, math.trunc
    first = {}
    for i, (word, pcm) in enumerate(paired):
        value = f32_word(word) * 32768.0
        assert math.isfinite(value)
        reference = oracle(value)
        counters["clipped"] += not (-32768 <= value <= 32767)
        counters["cvtps_model_differences"] += clamp(alternatives[worker_mode](value)) != pcm
        if reference != pcm:
            delta = abs(reference - pcm)
            counters["peak_lsb"] = max(counters["peak_lsb"], delta)
            counters["mismatches"] += 1
            is_tie = abs(value) - int(abs(value)) == 0.5
            counters["non_ties"] += not is_tie
            label = "tie" if is_tie else "non-tie"
            first.setdefault(label, (i, word, f"{value:.12g}", reference, pcm))
    return paired, counters, first, worker_mode


def run(folder, output, arms=ARMS, expected_rc="inherited"):
    output.mkdir(parents=True, exist_ok=True)
    fields = ["arm", "first_submitter_rc", "worker_rc", "lanes", "mismatches",
              "non_ties", "peak_lsb", "cvtps_model_differences", "clipped"]
    all_pairs = {}
    with (output / "worker-summary.tsv").open("w", newline="") as summary, (output / "worker-witnesses.tsv").open("w", newline="") as witness:
        a = csv.DictWriter(summary, fields, delimiter="\t", lineterminator="\n")
        b = csv.writer(witness, delimiter="\t", lineterminator="\n")
        a.writeheader()
        b.writerow(["arm", "first_submitter_rc", "worker_rc", "kind", "ordinal", "float_bits", "scaled_pcm", "away_oracle", "pcm"])
        for arm in arms:
            for mode in range(4):
                pairs, counters, first, actual_rc = arm_result(arm, mode, folder, expected_rc)
                all_pairs[arm, mode] = (actual_rc, pairs)
                a.writerow(dict(arm=arm, first_submitter_rc=mode, worker_rc=actual_rc, lanes=len(pairs), **counters))
                b.writerows((arm, mode, actual_rc, label, *data) for label, data in first.items())
                if arm == "f21a0d60":
                    assert counters["cvtps_model_differences"] == 0, (arm, mode, counters)
    with (output / "worker-comparison.tsv").open("w", newline="") as stream:
        w = csv.writer(stream, delimiter="\t", lineterminator="\n")
        w.writerow(["reference", "candidate", "first_submitter_rc", "worker_rc", "lanes", "float_bit_differences", "pcm_differences", "peak_pcm"])
        comparisons = [
            ("145c1169", "06e452d9"), ("06e452d9", "buffered"), ("06e452d9", "f21a0d60"),
            ("f21a0d60", "4649-exact-pcm"), ("06e452d9", "4649-exact-pcm"),
            ("f21a0d60", "4649-preserve-pcm"), ("06e452d9", "4649-preserve-pcm"),
        ]
        for stock, arm in comparisons:
            if stock not in arms or arm not in arms:
                continue
            for mode in range(4):
                a_mode, reference = all_pairs[stock, mode]
                b_mode, candidate = all_pairs[arm, mode]
                assert a_mode == b_mode, "comparison requires equal observed RC"
                assert len(reference) == len(candidate)
                difference = [abs(a[1] - b[1]) for a, b in zip(reference, candidate)]
                w.writerow([
                    stock, arm, mode, a_mode, len(reference),
                    sum(a[0] != b[0] for a, b in zip(reference, candidate)),
                    sum(delta != 0 for delta in difference), max(difference),
                ])
                if (stock, arm) == ("06e452d9", "buffered"):
                    assert reference == candidate


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--arms", nargs="+", default=ARMS, choices=(*ARMS, "4649-preserve-pcm"))
    parser.add_argument("--expected-rc", choices=("inherited", "recorded"), default="inherited")
    args = parser.parse_args()
    run(args.capture, args.output, args.arms, args.expected_rc)
