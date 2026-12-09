#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Add the fixture to a disposable Larp checkout before building the tests."""

from pathlib import Path
import shutil
import sys


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: prepare.py DISPOSABLE_CHECKOUT")
    checkout = Path(sys.argv[1])
    fixture = Path(__file__).with_name("wave64_half.rs")
    tests = checkout / "crates/larp-shader/src/emit/buffer_tests.rs"
    original = tests.read_text(encoding="utf-8")
    anchor = "mod gpu {\n"
    include = "    mod wave64_half;\n"
    if original.count(anchor) != 1 or include in original:
        sys.exit(f"unexpected state in {tests}")
    target = tests.with_suffix("") / "gpu" / fixture.name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(fixture, target)
    tests.write_text(original.replace(anchor, anchor + include, 1), encoding="utf-8")


if __name__ == "__main__":
    main()
