#!/usr/bin/env python3
"""Compare measured masked FP16 reductions with the guest tree and a wide sum."""

import argparse
import csv
from collections import Counter
from itertools import groupby
from pathlib import Path
import runpy


reference = runpy.run_path(str(Path(__file__).with_name("verify-results.py")))


def compare(baseline, wide_readback, witnesses):
    counts = Counter()
    with (
        baseline.open(newline="") as base_file,
        wide_readback.open(newline="") as wide_file,
        witnesses.open("w", newline="") as witness_file,
    ):
        by_case = reference["case_key"]
        base = groupby(csv.DictReader(base_file, delimiter="\t"), by_case)
        wide = groupby(csv.DictReader(wide_file, delimiter="\t"), by_case)
        writer = csv.writer(witness_file, delimiter="\t", lineterminator="\n")
        writer.writerow(("pattern", "case", "mask", "a", "b", "active_lanes",
                         "guest_tree", "observed_sum", "terms_by_lane"))
        for (base_key, base_rows), (wide_key, wide_rows) in zip(base, wide, strict=True):
            assert base_key == wide_key, (base_key, wide_key)
            pattern, case, mask, a, b = base_key
            tree = reference["tree"](pattern, mask, a, b)
            terms = {lane: reference["term"](pattern, lane, a, b)
                     for lane in range(64) if mask >> lane & 1}
            # All terms in this fixture are multiples of 2^-17 with magnitude
            # below 2, so any sum of up to 64 is representable in binary32.
            total = reference["half_bits"](sum(reference["half_value"](x) for x in terms.values()))
            counts["vectors"] += 1
            counts["nonempty_vectors"] += bool(terms)
            observed = {}
            for lane, (base_row, wide_row) in enumerate(zip(base_rows, wide_rows, strict=True)):
                assert int(base_row["lane"]) == int(wide_row["lane"]) == lane
                active = lane in terms
                assert int(base_row["active"]) == int(wide_row["active"]) == active
                expected = tree if active else reference["SENTINEL"]
                assert int(base_row["want"], 16) == int(wide_row["want"], 16) == expected
                assert int(base_row["got"], 16) == expected
                actual = int(wide_row["got"], 16)
                observed[lane] = actual
                counts["active_words" if active else "inactive_words"] += 1
                if active:
                    counts["differing_active_words"] += actual != tree
                    counts["wide_oracle_word_errors"] += actual != total
                else:
                    counts["inactive_write_errors"] += actual != expected
            assert list(observed) == list(range(64))
            active_values = {observed[lane] for lane in terms}
            if active_values - {tree}:
                counts["differing_vectors"] += 1
                result = ",".join(f"{word:04x}" for word in sorted(active_values))
                assert all(word <= 0xffff for word in active_values)
                writer.writerow((pattern, case, f"{mask:016x}", a, b, len(terms), f"{tree:04x}",
                                 result, ",".join(f"{lane}={word:04x}" for lane, word in terms.items())))
    assert not counts["inactive_write_errors"] and not counts["wide_oracle_word_errors"], counts
    print("metric\tvalue")
    for key in ("vectors", "nonempty_vectors", "active_words", "inactive_words",
                "differing_vectors", "differing_active_words", "wide_oracle_word_errors",
                "inactive_write_errors"):
        print(key, counts[key], sep="\t")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("wide_readback", type=Path)
    parser.add_argument("witnesses", type=Path)
    args = parser.parse_args()
    compare(args.baseline, args.wide_readback, args.witnesses)
