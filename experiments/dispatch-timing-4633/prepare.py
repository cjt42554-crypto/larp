"""Export the pinned revision, apply the candidate, optionally add the hardware fixture."""

import argparse
import io
import os
from pathlib import Path
import shutil
import subprocess as sp
import tarfile
import tempfile

KIT = Path(__file__).resolve().parent
BASE = (KIT / "REVISION").read_text().strip()
TREE = "3d63c733b30009f92b1eaa76bb7499be7e9f871c"
MODULE = Path("crates/larp-gpu/src/cardzones/selected_dispatch")


def export(repo, dest):
    dest.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        def git(*args):
            return sp.check_output(["git", "-C", repo, *args], env=env)

        git("read-tree", BASE)
        git("apply", "--cached", "--whitespace=error-all", KIT / "selected-dispatch-timing.patch")
        tree = git("write-tree").decode().strip()
        if tree != TREE:
            raise RuntimeError(f"Unexpected tree {tree}")
        with tarfile.open(fileobj=io.BytesIO(git("archive", TREE))) as archive:
            archive.extractall(dest, filter="data")
    print(f"Verified candidate tree {tree}")


def hardware(dest, dxc):
    folder = dest / MODULE
    shader = KIT / "hardware" / "counter.hlsl"
    for entry, profile, suffix in (("main", "cs_6_0", "dxil"), ("TEST_ROOT", "rootsig_1_1", "root")):
        sp.run([dxc, "-E", entry, "-T", profile, "-Fo", folder / f"counter.{suffix}", shader], check=True)
    shutil.copyfile(KIT / "hardware" / "hardware_checks.rs", folder / "hardware_checks.rs")
    with folder.with_suffix(".rs").open("a", encoding="utf-8", newline="\n") as f:
        f.write("\n#[cfg(test)]\nmod hardware_checks;\n")


def portable(dest):
    out = dest / "portable"
    out.mkdir()
    shutil.copyfile(dest / MODULE / "batch.rs", out / "batch.rs")
    for file in ("format_witness.rs", "reservation_cost.rs"):
        shutil.copyfile(KIT / file, out / file)
    (out / "tests.rs").write_text("mod batch;\n", encoding="utf-8")
    ext = ".exe" if os.name == "nt" else ""
    def build(name, *flags):
        exe = out / (name + ext)
        sp.run(["rustc", "--edition", "2024", "-A", "dead_code", *flags,
                out / (name + ".rs"), "-o", exe], check=True)
        return exe
    sp.run([build("tests", "--test")], check=True)
    fixture = build("format_witness")
    for arm in ("a", "b"):
        (out / f"authored-{arm}.txt").write_bytes(sp.check_output([fixture, arm]))
    (out / "reservations.tsv").write_bytes(sp.check_output([build("reservation_cost", "-O")]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--hardware", action="store_true")
    parser.add_argument("--portable", action="store_true")
    parser.add_argument("--dxc", default=os.environ.get("DXC", "dxc"))
    args = parser.parse_args()
    dest = args.destination.resolve()
    export(args.repo.resolve(), dest)
    if args.hardware:
        hardware(dest, args.dxc)
    if args.portable:
        portable(dest)


if __name__ == "__main__":
    main()
