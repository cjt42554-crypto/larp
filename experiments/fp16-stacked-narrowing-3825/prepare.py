#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare a test-only replay of #3825 and the #4489 stack."""

import argparse
from pathlib import Path
import shutil
import subprocess
import tarfile


NARROW = "c362fe0566c5c8af350789b1de3df218870a22c1"
ORACLE = "22cb6ac50603c16ccf1c6a3a67472ec33e2efe26"
STACK = "2521015368b82d7ccded74874172a6fb19e2f148"
EXTRA_CASES = """            ([0x0001, 0x8001, 0x0002], [0x0001, 0x8001, 0x03ff]),
            ([0x0001, 0x0001, 0xc000], [0x0001, 0x8001, 0x0400]),
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("role", choices=("baseline", "candidate"))
    parser.add_argument("--witnesses-only", action="store_true")
    args = parser.parse_args()
    source = Path(__file__).resolve().parent
    git = ["git", "-C", str(args.repo.resolve())]
    revision = NARROW
    if args.role == "candidate":
        result = subprocess.check_output([*git, "merge-tree", "--write-tree", NARROW, ORACLE], text=True)
        assert result.strip() == STACK, result
        revision = STACK
    args.destination.mkdir()
    with subprocess.Popen([*git, "archive", revision], stdout=subprocess.PIPE) as producer:
        with tarfile.open(fileobj=producer.stdout, mode="r|") as tree:
            tree.extractall(args.destination, filter="data")
        assert producer.wait() == 0

    if args.role == "baseline":
        subprocess.run(["git", "apply", str(source / "reference-with-narrow.patch")],
                       cwd=args.destination, check=True)
    emit = args.destination / "crates/larp-shader/src/emit"
    tests = emit / "buffer_tests.rs"
    text = tests.read_text()
    name = "    fn fused_half_multiply_add_rounds_once() {"
    start = text.index(name)
    stop = text.index("\n    }", start)
    test = text[start:stop]
    if args.witnesses_only:
        case_start = test.index("        let cases = [")
        case_stop = test.index("        ];", case_start)
        test = test[:case_start] + "        let cases = [\n" + EXTRA_CASES + test[case_stop:]
        old = "        for rounding in [Rounding::NearestEven, Rounding::TowardZero] {"
        new = """        let rounding = match std::env::var("LARP_FP16_WITNESS_MODE").unwrap().as_str() {
            "rne" => Rounding::NearestEven,
            "rtz" => Rounding::TowardZero,
            _ => panic!("use rne or rtz"),
        };
        for rounding in [rounding] {"""
        assert test.count(old) == 1
        test = test.replace(old, new)
        marker = "#[cfg(windows)]\nmod gpu {\n"
        nested = emit / "buffer_tests/gpu/narrow_wave64.rs"
        nested.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / nested.name, nested)
    else:
        marker = None
        old = "            ([0x03ff, 0x3c00, 0x0001], [0x83ff, 0x3c00, 0x8001]),\n"
        comment = """            // A product of one subnormal step squared can cross an RTZ
            // boundary without changing the nearest-even half.
"""
        assert test.count(old) == 1
        test = test.replace(old, old + comment + EXTRA_CASES)
    text = text[:start] + test + text[stop:]
    if marker is not None:
        assert text.count(marker) == 1
        text = text.replace(marker, marker + "    mod narrow_wave64;\n")
    tests.write_text(text)


if __name__ == "__main__":
    main()
