#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage the case list and test module at a known Larp revision."""

import argparse
from pathlib import Path
import shutil
import subprocess
import tarfile

from cases import cases


REVISION = "fa29b64edab86746ee7b1dbbb99984b42e517077"
HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("larp_repo", type=Path)
    parser.add_argument("checkout", type=Path)
    args = parser.parse_args()
    destination = args.checkout.resolve()
    destination.mkdir(parents=True)
    with subprocess.Popen(
        ["git", "-C", args.larp_repo.resolve(), "archive", REVISION], stdout=subprocess.PIPE
    ) as export:
        with tarfile.open(fileobj=export.stdout, mode="r|") as stream:
            stream.extractall(destination, filter="data")
        if export.wait():
            raise RuntimeError(f"git archive failed for {REVISION}")

    tests = destination / "crates/larp-shader/src/emit/buffer_tests.rs"
    module = tests.parent / "buffer_tests/gpu/dxil_probe.rs"
    module.parent.mkdir(parents=True)
    shutil.copyfile(HERE / "dxil_probe.rs", module)
    text = tests.read_text()
    anchor = "mod gpu {"
    assert text.count(anchor) == 1
    tests.write_text(text.replace(anchor, f"{anchor}\n    mod dxil_probe;", 1))

    with (destination.parent / "cases.tsv").open("w") as output:
        print("case\ta\tb\tc", file=output)
        for label, (a, b, c) in cases():
            print(f"{label}\t{a:08x}\t{b:08x}\t{c:08x}", file=output)


if __name__ == "__main__":
    main()
