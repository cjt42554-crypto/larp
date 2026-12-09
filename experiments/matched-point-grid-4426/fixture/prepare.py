"""Build exact production snapshots with the same test-only D3D12 readback fixture."""

import argparse
from hashlib import sha256
from pathlib import Path
import subprocess


root = Path(__file__).resolve().parent
revisions = {
    "parent": ("9135afc812c1e42a41f1f9ef49b0fd6ad336aa4a", "adcc8afd88cc5813fa75943157a74d32c8f61b280930b87708d141f616d25925"),
    "original": ("332aebddf4f6d227c8d7b4ec5cf0192dbba592ac", "ce1af561909ebf8ab21e8435e2eb6d2313fa29d598f9f78ff434278789361526"),
    "revised": ("a905289e0e5417976881691443a802f11e806162", "18779e232ff96c33808914c20012a512e39919c92f3f5a992aeb16dc47f5323f"),
}
emit = Path("crates/larp-shader/src/emit")
test = emit / "buffer_tests.rs"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--repo", type=Path, required=True)
parser.add_argument("--build", type=Path, required=True)
args = parser.parse_args()


def git(*params):
    return subprocess.check_output(["git", "-C", str(args.repo), *params])


def substitute(text, old, new):
    assert text.count(old) == 1
    return text.replace(old, new)


harness = git("show", f"{revisions['revised'][0]}:{test.as_posix()}").decode()
harness = substitute(harness, "mod gpu {\n", "mod gpu {\n    mod boundary;\n")
variant = "        Texture { width: u32, levels: u16 },"
harness = substitute(harness, variant, variant + "\n        PrecisionTexture { width: u32 },")
target = "                    TestView::Store => {"
harness = substitute(harness, target, (root / "texture32.rs").read_text().rstrip() + "\n" + target)
helper = (root / "mip_samples.rs").read_text()
helper = helper[:helper.index("const WIDTH:")] + helper[helper.index("fn guest_shader("):helper.index("#[test]")]
probe = helper + (root / "boundary.rs").read_text()
for role, (commit, digest) in revisions.items():
    snapshot = args.build / role
    snapshot.mkdir(parents=True, exist_ok=True)
    archive = git("archive", "--format", "tar", commit)
    subprocess.run(["tar", "-xf", "-", "-C", str(snapshot)], input=archive, check=True)
    (snapshot / test).write_text(harness, newline="\n", encoding="utf-8")
    module = snapshot / emit / "buffer_tests/gpu/boundary.rs"
    module.parent.mkdir(parents=True, exist_ok=True)
    module.write_text(probe, newline="\n", encoding="utf-8")
    lower = (snapshot / emit / "lower.rs").read_bytes()
    assert sha256(lower).hexdigest() == digest
    print(role, commit, digest, sep="\t")
