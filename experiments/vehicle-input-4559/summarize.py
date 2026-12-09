#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Extract selected mapping witnesses and test outcomes from the CPU runs."""

import csv
import re

from verify_input import HERE


VARIANTS = ("release", "main", "latest", "historical", "pr3247", "pr3173", "signatures-only", "integrated")


def chosen(row):
    key, state, profile = row["input"], row["stage"], row["profile"]
    if key in ("LCtrl", "RCtrl"):
        return True
    if profile == "modern":
        return key in ("R", "Backspace") and state == "drive"
    if key in ("Q", "Tab+Q", "LMB+RMB"):
        return state in ("drive", "wheel")
    if key == "W":
        return state in ("cine", "driver-shop-open")
    return key in ("Backspace", "B") and state == "drive"


def main():
    reports = HERE / "results"
    reports.mkdir(exist_ok=True)
    runs = HERE / "runs"
    with (reports / "selected-inputs.tsv").open("w", newline="", encoding="utf-8") as raw, \
         (reports / "unit-test-stages.tsv").open("w", newline="", encoding="utf-8") as stage:
        table = csv.writer(raw, delimiter="\t", lineterminator="\n")
        fields = ("profile", "stage", "input", "buttons", "left_y", "LT", "RT")
        table.writerow(("variant", *fields))
        tests = csv.writer(stage, delimiter="\t", lineterminator="\n")
        tests.writerow(("variant", "compile_errors", "passed", "failed", "failing_tests"))
        failures = (runs / "git-auto/compile.log").read_text().count("error[E0061]")
        assert failures == 6
        tests.writerow(("git-auto", failures, "n/a", "n/a", "not run"))
        for variant in VARIANTS:
            path = runs / variant
            log = (path / "tests.log").read_text()
            count = re.search(r"test result: .*? (\d+) passed; (\d+) failed", log).groups()
            failed = re.findall(r"^test (\S+) \.\.\. FAILED$", log, re.M)
            tests.writerow((variant, 0, *count, ", ".join(failed) or "none"))
            with (path / "cases.tsv").open(encoding="utf-8") as matrix:
                for row in csv.DictReader(matrix, delimiter="\t"):
                    if chosen(row):
                        table.writerow((variant, *(row[key] for key in fields)))


if __name__ == "__main__":
    main()
