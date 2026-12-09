#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Add the lane-indexed narrowing replay to a disposable checkout of #3825."""

import argparse
from hashlib import sha256
from pathlib import Path
import shutil

BUFFER_TESTS_SHA256 = "ec459e4fa3129076b7195cb00fa594b57acf61ef6e688e01ba3b4433f2ccafae"
LOWERING_SHA256 = "2bc6faa4ac9ebd350a91451d29ce3f7fb4c0ed651632cfec267979f81943bb62"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    args = parser.parse_args()
    emit = args.checkout / "crates/larp-shader/src/emit"
    tests = emit / "buffer_tests.rs"
    data = tests.read_bytes()
    assert sha256(data).hexdigest() == BUFFER_TESTS_SHA256, "Expected the untouched #3825 unit tests"
    assert sha256((emit / "lower.rs").read_bytes()).hexdigest() == LOWERING_SHA256, "Expected the #3825 lowering"
    marker = b"#[cfg(windows)]\nmod gpu {\n"
    assert data.count(marker) == 1
    probe = emit / "buffer_tests/gpu/narrow_wave64.rs"
    assert not probe.exists()
    probe.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__).with_name("narrow_wave64.rs"), probe)
    tests.write_bytes(data.replace(marker, marker + b"    mod narrow_wave64;\n"))


if __name__ == "__main__":
    main()
