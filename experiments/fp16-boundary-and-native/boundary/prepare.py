#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare independent disposable shader-emitter builds at the #4489 replay."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tarfile

REVISION = "a557e21a4f34e14f40a1d75dbaa6e3c96ad8c4b9"


def replace_one(text, before, after):
    assert text.count(before) == 1, before
    return text.replace(before, after)


def archive(repo, path):
    path.mkdir()
    with subprocess.Popen(["git", "-C", repo, "archive", REVISION], stdout=subprocess.PIPE) as proc:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as archive_file:
            archive_file.extractall(path, filter="data")
        if proc.wait():
            raise RuntimeError(f"Missing {REVISION} in {repo}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--branch-candidate", action="store_true")
    args = parser.parse_args()
    src = Path(__file__).resolve().parent
    archive(args.repo.resolve(), args.checkout)
    if args.branch_candidate:
        subprocess.run(["git", "init", "--quiet", args.checkout], check=True)
        subprocess.run(["git", "apply", "--check", src / "branch.patch"], cwd=args.checkout, check=True)
        subprocess.run(["git", "apply", src / "branch.patch"], cwd=args.checkout, check=True)
    emit = args.checkout / "crates/larp-shader/src/emit"
    tests = emit / "buffer_tests.rs"
    test_folder = emit / "buffer_tests/gpu"
    test_folder.mkdir(parents=True, exist_ok=True)
    for test in ["packed_timing", "wave_half"]:
        shutil.copyfile(src / f"{test}.rs", test_folder / f"{test}.rs")
    tests.write_text(replace_one(tests.read_text(), "mod gpu {",
                                 "mod gpu {\n    mod packed_timing;\n    mod wave_half;"))


if __name__ == "__main__":
    main()
