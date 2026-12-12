#!/usr/bin/env python3
"""Export a pinned source tree to a new folder. Never switch an existing checkout."""

from pathlib import Path
import csv, os, subprocess as sp, sys, tempfile, tarfile
from hashlib import sha256

ROOT = Path(__file__).resolve().parents[1]


def rows(name):
    with (ROOT / "results" / (name + ".tsv")).open() as f:
        return list(csv.DictReader(f, delimiter="\t"))


PINS = {r["arm"]: r for r in rows("commits")}


def export(repo, tag, dest, via_patch=False):
    repo = repo.resolve(strict=True)
    if dest.exists():
        raise FileExistsError(dest)
    env = os.environ.copy()

    def git(*params, text=True):
        data = sp.check_output(["git", "-C", str(repo), *params], env=env)
        return data.decode().strip() if text else data

    with tempfile.TemporaryDirectory() as tmp:
        env["GIT_INDEX_FILE"] = str(Path(tmp) / "index")

        def tree_for(arm):
            row = PINS[arm]
            if via_patch and row["patch_base"] != "-":
                base = tree_for(row["patch_base"])
                git("read-tree", base)
                patch = ROOT / "patches" / row["patch"]
                git("apply", "--check", "--cached", "--whitespace=error-all", patch)
                git("apply", "--cached", "--whitespace=error-all", patch)
                tree = git("write-tree")
            else:
                tree = git("rev-parse", row["commit"] + "^{tree}")
            if tree != row["tree"]:
                raise ValueError((arm, tree))
            return tree

        result = tree_for(tag)
        archive = Path(tmp) / "export.tar"
        git("archive", "--format=tar", "-o", archive, result)
        dest.mkdir(parents=True)
        with tarfile.open(archive) as source:
            source.extractall(dest, filter="data")
        for row in rows("files"):
            if row["arm"] != tag:
                continue
            file = dest / row["source"]
            if sha256(file.read_bytes()).hexdigest() != row["sha256"]:
                raise ValueError(file)
        print(tag, PINS[tag]["commit"], result)


if __name__ == "__main__":
    export(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), "--patches" in sys.argv[4:])
