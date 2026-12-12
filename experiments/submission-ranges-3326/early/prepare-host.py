#!/usr/bin/env python3
"""Build one source copy with the real planner and the unmodified reference."""
import argparse
from pathlib import Path
import shutil
import subprocess as sp

PIN = "6bf24d1fb2da9621ddd9af4710727e5f2d2781ae"
SOURCE = "crates/larp-gpu/src/host/sendprep.rs"
HERE = Path(__file__).resolve().parent

def prepare(repo, tree):
    tree.mkdir()
    with sp.Popen(["git", "-C", repo, "archive", PIN], stdout=sp.PIPE) as proc:
        sp.run(["tar", "-xf", "-", "-C", tree], stdin=proc.stdout, check=True)
        assert proc.wait() == 0
    path = tree / SOURCE
    original = path.read_text()
    start = original.index("fn plan_bounds(")
    stop = original.index("/// Cheap zero-allocation", start)
    upstream = original[start:stop].replace("fn plan_bounds(", "fn uncut_planner(", 1)
    sp.run(["git", "-C", tree, "apply", "--whitespace=error-all", HERE / "planner-stop.patch"], check=True)
    body = path.read_text()
    assert body != original and "if t >= targets.len() {\n            break;" in body
    assert (body[:start] == original[:start] and body.endswith(original[stop:]))
    path.write_text(body + "\n#[cfg(test)]\n" + upstream +
                    '#[cfg(test)]\n#[path = "host-lists.rs"]\nmod planner_probe;\n')
    shutil.copyfile(HERE / "host-lists.rs", path.with_name("host-lists.rs"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("new_dir", type=Path)
    args = parser.parse_args()
    prepare(args.repo.resolve(), args.new_dir.resolve())
