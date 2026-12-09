"""Install the DXC readback fixture in a disposable checkout."""

from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

REVISION = "1243a7b09f00129114726d15fea8db49b944b666"
repo, target = (Path(v).resolve() for v in sys.argv[1:])
target.mkdir()
with subprocess.Popen(
    ["git", "-C", repo, "archive", REVISION], stdout=subprocess.PIPE,
) as archive:
    with tarfile.open(fileobj=archive.stdout, mode="r|") as stream:
        stream.extractall(target, filter="data")
    if archive.wait():
        raise RuntimeError("git archive failed")

emit = target / "crates/larp-shader/src/emit"
module = emit / "buffer_tests/gpu/precise_mad.rs"
module.parent.mkdir(parents=True)
shutil.copyfile(Path(__file__).with_name("precise_mad.rs"), module)
test_source = emit / "buffer_tests.rs"
code = test_source.read_text()
anchor = "mod gpu {"
assert code.count(anchor) == 1
test_source.write_text(code.replace(anchor, anchor + "\n    mod precise_mad;"))
