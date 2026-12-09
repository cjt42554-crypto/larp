"""Install the local MED3 fixture in an archive of an exact Larp revision."""

import argparse
from pathlib import Path
import shutil
import subprocess
import tarfile

parser = argparse.ArgumentParser()
parser.add_argument("source", type=Path)
parser.add_argument("destination", type=Path)
parser.add_argument("revision")
parser.add_argument("--patch", type=Path, help="optional local patch for an emit-only smoke")
args = parser.parse_args()
destination = args.destination.resolve()
destination.mkdir()
with subprocess.Popen(
    ["git", "-C", args.source.resolve(), "archive", args.revision], stdout=subprocess.PIPE,
) as archive:
    with tarfile.open(fileobj=archive.stdout, mode="r|") as stream:
        stream.extractall(destination, filter="data")
    if archive.wait():
        raise RuntimeError(f"cannot archive {args.revision}")

if args.patch is not None:
    subprocess.run(["git", "apply", args.patch.resolve()], cwd=destination, check=True)
emit = destination / "crates/larp-shader/src/emit"
test_source = emit / "buffer_tests.rs"
module = emit / "buffer_tests/gpu/med3_warp_probe.rs"
module.parent.mkdir(parents=True)
shutil.copyfile(Path(__file__).with_name("probe.rs"), module)
text = test_source.read_text()
anchor = "mod gpu {"
assert text.count(anchor) == 1
test_source.write_text(text.replace(anchor, anchor + "\n    mod med3_warp_probe;"))
