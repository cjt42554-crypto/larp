#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Export the pinned Larp commits into new, separate benchmark checkouts."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile


HERE = Path(__file__).resolve().parent
REVISIONS = {
    "baseline": "aad75b9e7399280b8c1227e45706cc50b20812e0",
    "exploratory": "0f8ee0a1dc7eb77f44d06e1cacd9aa663c3fa449",
}
EMITTER = Path("crates/larp-shader/src/emit")
PRODUCTION = [
    "bitcode.rs", "bitcode/opt.rs", "bitcode/pairs.rs", "lower.rs", "mod.rs",
]


def prepare(repo, root, variant, revision):
    assert re.fullmatch("[0-9a-f]{40}", revision)
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")}
    git = ["git", "-C", str(repo)]
    subprocess.run([*git, "cat-file", "-e", f"{revision}^{{commit}}"], check=True, env=env)
    source = root / f"src-{variant}"
    artifacts = root / variant
    source.mkdir()
    with subprocess.Popen([*git, "archive", revision], stdout=subprocess.PIPE, env=env) as archive:
        with tarfile.open(fileobj=archive.stdout, mode="r|") as files:
            files.extractall(source, filter="data")
        if archive.wait():
            raise RuntimeError(f"git archive failed for {revision}")
    artifacts.mkdir()
    provenance = []
    for file in PRODUCTION:
        relative = EMITTER / file
        data = (source / relative).read_bytes()
        assert data == subprocess.check_output([*git, "show", f"{revision}:{relative}"], env=env)
        provenance.append(f"{sha256(data).hexdigest()}  {relative}")
    (artifacts / "revision").write_text(revision + "\n")
    (artifacts / "production.sha256").write_text("\n".join(provenance) + "\n")

    test = source / EMITTER / "buffer_tests.rs"
    fixture = test.parent / "buffer_tests/gpu/f32_timing.rs"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(HERE / fixture.name, fixture)
    code = test.read_text()
    assert code.count("mod gpu {") == 1
    test.write_text(code.replace("mod gpu {", "mod gpu {\n    mod f32_timing;", 1))
    print(f"{variant}\t{revision}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="Larp clone with both pinned commits")
    parser.add_argument("scratch", type=Path, help="new directory for both snapshots")
    args = parser.parse_args()
    repo = args.repo.resolve(strict=True)
    root = args.scratch.resolve()
    root.mkdir()
    for variant, revision in REVISIONS.items():
        prepare(repo, root, variant, revision)


if __name__ == "__main__":
    main()
