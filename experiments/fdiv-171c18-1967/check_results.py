#!/usr/bin/env python3
"""Verify both A/B matrices and the only changed words in the diagnostic."""
import csv
from pathlib import Path
import sys

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent / "evidence")


def read(name):
    with (ROOT / name).open(newline="") as source:
        return list(csv.DictReader(source, delimiter="\t"))


def main():
    samples = {}
    failures = {("negative", "00000000", "00000001"), ("negative", "00000001", "00000000")}
    for mode in ("", "alt-"):
        rows = read(mode + "cases.tsv")
        assert len(rows) == 270
        summaries = read(mode + "runs.tsv")
        assert len(summaries) == 6
        for s in summaries:
            gpu, run = s["gpu"], s["run"]
            baseline_errors = 2 if gpu == "radeon" else 0
            fixed = baseline_errors if mode else 0
            assert int(s["base_guard_errors"]) == baseline_errors
            assert int(s["candidate_guard_errors"]) == baseline_errors - fixed
            assert int(s["raw_ab_word_differences"]) == int(s["ab_errors"]) == fixed
            assert int(s["compared_cases"]) == 45 and int(s["verified_markers"]) == 90
            assert int(s["guard_controls_per_variant"]) == 10
            for col in ("base_plain_errors", "candidate_plain_errors", "marker_errors",
                        "nan_payload_differences", "nan_encoding_differences"):
                assert int(s[col]) == 0
            assert s["result"] == ("FAIL" if baseline_errors else "PASS")
        for r in rows:
            key = r["gpu"], r["run"], r["case"]
            assert (mode, key) not in samples
            fault = (r["fixture"], r["x"], r["y"]) in failures and r["gpu"] == "radeon"
            assert r["base_marker"] == r["candidate_marker"] == r["expected_marker"]
            assert r["base_quotient"] == r["candidate_quotient"]
            assert r["base_plain"] == r["candidate_plain"]
            if fault:
                assert r["base_legacy"] == "80000000"
                assert r["candidate_legacy"] == ("00000000" if mode else "80000000")
            else:
                assert r["base_legacy"] == r["candidate_legacy"]
            assert (r["base_guard"] == "FAIL") == fault
            assert (r["candidate_guard"] == "FAIL") == (fault and not mode)
            sample = tuple(r[k] for k in ("fixture", "x", "y", "base_quotient", "base_legacy", "base_plain"))
            if mode:
                assert sample == samples["", key]
            samples[mode, key] = sample
    assert {k[1] for k in samples} == {(gpu, str(run), str(case)) for gpu in ("nvidia", "radeon")
                                      for run in range(1, 4) for case in range(1, 46)}
    print("540 input pairs checked. The update matched. The diagnostic changed six RADV guard words.")


if __name__ == "__main__":
    main()
