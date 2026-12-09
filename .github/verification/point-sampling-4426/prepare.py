"""Build isolated source snapshots, changing only test code for base/exact-head."""

import argparse
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
import subprocess


root = Path(__file__).resolve().parent
head = "332aebddf4f6d227c8d7b4ec5cf0192dbba592ac"
base = "9135afc812c1e42a41f1f9ef49b0fd6ad336aa4a"
main = "fa29b64edab86746ee7b1dbbb99984b42e517077"
emit = Path("crates/larp-shader/src/emit")
test_file = emit / "buffer_tests.rs"
block_start = "            // A point sampler of the console with its truncation bit clear"
step = "                let step = self.s.m.f32((1.0f32 / 512.0).to_bits());"
new_step = step.replace("512.0", "128.0")
locks = {
    "base": "adcc8afd88cc5813fa75943157a74d32c8f61b280930b87708d141f616d25925",
    "head": "ce1af561909ebf8ab21e8435e2eb6d2313fa29d598f9f78ff434278789361526",
    "step": "d230d0fe2eb4e40d5fb012dd10c56edd0a16bbbd84a5d004b818da224350ef18",
    "review": "512fea63b2cc285b7c1ddff8752030fa40591f86b189a4eb103a96b065b06bd4",
}
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--repo", type=Path, default=root.parents[1] / "larp")
parser.add_argument("--build", type=Path, default=root / "build")
parser.add_argument("--variant", choices=locks)
parser.add_argument("--with-linear", action="store_true", help="include the mip-linear readback test")
options = parser.parse_args()


def git(*args):
    return subprocess.check_output(["git", "-C", str(options.repo), *args])


parent_lines = [line for line in git("cat-file", "-p", head).decode().split("\n\n", 1)[0].splitlines()
                if line.startswith("parent ")]
assert parent_lines == [f"parent {base}"]
assert not git("diff", base, main, "--",
               (emit / "lower.rs").as_posix(), (emit / "host.rs").as_posix(),
               (emit / "sampler.rs").as_posix())
harness = git("show", f"{head}:{test_file.as_posix()}").decode()
harness = harness.replace("mod gpu {\n", "mod gpu {\n    mod mip_samples;\n", 1)
harness = harness.replace("texture: Option<u32>,", "texture: Option<(u32, u16)>,", 1)
harness = harness.replace("texture: Some(w)", "texture: Some((w, 1))", 1)
start = harness.index("                    _ if t.texture.is_some() => {")
end = harness.index("                    None => {", start)
harness = harness[:start] + (root / "texture.rs").read_text().rstrip() + "\n" + harness[end:]
review = (root / "review-block.txt").read_text(encoding="utf-8").rstrip("\n")
assert review.startswith(block_start) and review.endswith(new_step)

for variant in (options.variant,) if options.variant else locks:
    rev = base if variant == "base" else head
    source = options.build / variant
    source.mkdir(parents=True, exist_ok=True)
    archive = git("archive", "--format", "tar", rev)
    subprocess.run(["tar", "-xf", "-", "-C", str(source)], input=archive, check=True)
    (source / test_file).write_text(harness, newline="\n", encoding="utf-8")
    test_module = source / emit / "buffer_tests/gpu/mip_samples.rs"
    test_module.parent.mkdir(parents=True, exist_ok=True)
    copyfile(root / test_module.name, test_module)
    if options.with_linear:
        test_module.write_text(test_module.read_text() + "\nmod mip_blend;\n", newline="\n")
        child = test_module.with_suffix("") / "mip_blend.rs"
        child.parent.mkdir(exist_ok=True)
        copyfile(root / child.name, child)
    lowering = source / emit / "lower.rs"
    txt = lowering.read_text(encoding="utf-8")
    if variant in ("step", "review"):
        assert txt.count(step) == 1
        if variant == "step":
            lowering.write_text(txt.replace(step, new_step), newline="\n", encoding="utf-8")
        else:
            lo = txt.index(block_start)
            hi = txt.index(step, lo) + len(step)
            lowering.write_text(txt[:lo] + review + txt[hi:], newline="\n", encoding="utf-8")
    else:
        assert lowering.read_bytes() == git("show", f"{rev}:{(emit / 'lower.rs').as_posix()}")
    digest = sha256(lowering.read_bytes()).hexdigest()
    assert digest == locks[variant], (variant, digest)
    print(variant, rev, digest, sep="\t")
