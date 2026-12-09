#!/usr/bin/env python3
"""Stage the local fixture in two exact source snapshots for replay."""

import argparse
import io
import json
import shutil
import subprocess
import tarfile
from pathlib import Path


SHAS = {
    "base": "b82c6f8a8f2347ceaf66d141c204bed23933912f",
    "head": "6655493c0085ad10fa57f6841ca4bb164cbf646a",
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("repository", type=Path, help="local Larp git repository with both commit objects")
    parser.add_argument("scratch", type=Path, help="new directory for the two source snapshots")
    args = parser.parse_args()
    repo = args.repository.resolve(strict=True)
    destination = args.scratch.resolve()
    destination.mkdir()
    fixture = Path(__file__).with_name("median_probe.rs")
    for name, sha in SHAS.items():
        archive = subprocess.check_output(["git", "-C", str(repo), "archive", "--format=tar", sha])
        tree = destination / name
        tree.mkdir()
        with tarfile.open(fileobj=io.BytesIO(archive)) as contents:
            contents.extractall(tree, filter="data")
        emit = tree / "crates/larp-shader/src/emit"
        scratch_fixture = emit / "median_4501_probe.rs"
        shutil.copy2(fixture, scratch_fixture)
        target = emit / "buffer_tests.rs"
        source = target.read_text(encoding="utf-8")
        opening = "mod gpu {"
        assert source.count(opening) == 1
        fixture_path = json.dumps(scratch_fixture.as_posix(), ensure_ascii=False)
        target.write_text(
            source.replace(opening, f"{opening}\n    #[path = {fixture_path}]\n    mod median_probe;", 1),
            encoding="utf-8",
            newline="\n",
        )
        print(f"{name} {sha} {tree}")


if __name__ == "__main__":
    main()
