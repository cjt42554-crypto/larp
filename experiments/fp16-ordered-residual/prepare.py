#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reconstruct both test revisions from the public base and PR head."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tarfile


HERE = Path(__file__).resolve().parent
BASE = "c63f5980c2b0a03781ec5b8a0fb6079ca1138ec4"
PR_HEAD = "11f4b76bfd87e1c6b56855521bc1007c8aa5037b"
PR_PATCH_ID = "735e0b2426e238af4bd60bf5a8e22ee6ca38b8a7"
ORDERED_PATCH = "f6e40194bebe3737b39663417fcc7c0dfad1e7e35062d719c90dda14bcece0ff"
LOWER = Path("crates/larp-shader/src/emit/lower.rs")
LOWER_BLOBS = {
    "two-sum": "548145ab25b3b4220eba7b26b19cfb12878bccf0",
    "ordered": "8ba072a36e204cfc7bbb954390a8ab8249bcc20f",
}

GIT_ENV = {
    key: value for key, value in os.environ.items()
    if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")
}


def git(*args, cwd=None, data=None):
    return subprocess.run(
        ["git", *args], cwd=cwd, input=data, env=GIT_ENV, check=True, stdout=subprocess.PIPE,
    ).stdout


def export(repo, dest):
    dest.mkdir()
    with subprocess.Popen(["git", "-C", str(repo), "archive", BASE], stdout=subprocess.PIPE,
                          env=GIT_ENV) as archive:
        with tarfile.open(fileobj=archive.stdout, mode="r|") as stream:
            stream.extractall(dest, filter="data")
        if archive.wait():
            raise RuntimeError(f"git archive failed for {BASE}")
    # A fresh repository confines patch application even if dest is inside another Git checkout.
    git("init", "-q", cwd=dest)


def apply(dest, patch):
    git("apply", "--check", "-", cwd=dest, data=patch)
    git("apply", "-", cwd=dest, data=patch)


def add_fixtures(dest):
    test = dest / "crates/larp-shader/src/emit/buffer_tests.rs"
    module_dir = test.parent / "buffer_tests/gpu"
    module_dir.mkdir(parents=True, exist_ok=True)
    for suite, fixture in (("timing", "packed_timing.rs"), ("static", "wave64_half.rs")):
        shutil.copyfile(HERE / suite / fixture, module_dir / fixture)
    text = test.read_text(encoding="utf-8")
    assert text.count("mod gpu {") == 1
    declarations = "mod gpu {\n    mod packed_timing;\n    mod wave64_half;"
    test.write_text(text.replace("mod gpu {", declarations, 1), encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="Larp clone containing the public base and PR commits")
    parser.add_argument("scratch", type=Path, help="new directory for both source snapshots")
    options = parser.parse_args()
    repo = options.repo.resolve(strict=True)
    for revision in (BASE, PR_HEAD):
        git("-C", str(repo), "cat-file", "-e", f"{revision}^{{commit}}")
    original = git("-C", str(repo), "show", "--no-ext-diff", "--no-textconv", "--format=", PR_HEAD)
    assert git("patch-id", "--stable", data=original).decode().split()[0] == PR_PATCH_ID
    ordering = (HERE / "ordered.patch").read_bytes().replace(b"\r\n", b"\n")
    assert sha256(ordering).hexdigest() == ORDERED_PATCH

    root = options.scratch.resolve()
    root.mkdir()
    for variant in ("two-sum", "ordered"):
        dest = root / f"src-{variant}"
        export(repo, dest)
        apply(dest, original)
        if variant == "ordered":
            apply(dest, ordering)
        blob = git("hash-object", "--no-filters", str(dest / LOWER)).decode().strip()
        assert blob == LOWER_BLOBS[variant], (variant, blob)
        add_fixtures(dest)
        print(f"{variant}\t{blob}")


if __name__ == "__main__":
    main()
