#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Replay low frame-rate caps using a local Git repository, without a title."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--rustc", default="rustc")
    args = parser.parse_args()
    with TemporaryDirectory(prefix=".low-cap-replay-", dir=ROOT) as temporary:
        scratch = Path(temporary)
        for name in ("fixture.rs", "prepare.py", "exercise.py"):
            shutil.copyfile(ROOT / name, scratch / name)
        subprocess.run(
            [sys.executable, "prepare.py", str(args.repo.resolve()), str(scratch)],
            cwd=scratch, check=True,
        )
        subprocess.run(
            [args.rustc, "--edition", "2024", "-A", "unused", "--crate-name", "low_cap_audit",
             "fixture.rs", "-o", "cap-witness"],
            cwd=scratch, check=True, timeout=30,
        )
        subprocess.run([sys.executable, "exercise.py"], cwd=scratch, check=True, timeout=60)


if __name__ == "__main__":
    main()
