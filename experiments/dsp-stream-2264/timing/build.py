"""Build the same synthetic audio worker on the exact parent and tip of #2264."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

PARENT = "13e71fe84009bd3fe9a8832f9b9776dd4b3195c4"
HEAD = "e902f10e05d751ccb3b4eb511627593b0133a6d7"
ROOT = Path(__file__).resolve().parent


def replace_once(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def install_fixture(tree):
    # Wire the unchanged DSP module into the repository's portable audio test crate.
    audio_lib = tree / "tools/audio-tests/src/lib.rs"
    old = "pub mod modules {\n    pub use crate::xasync;\n}"
    new = '''#[path = "../../../crates/larp-hle/src/modules/dsp.rs"]
pub(crate) mod dsp;

pub mod modules {
    pub use crate::xasync;
    pub(crate) use crate::dsp;
}'''
    audio_lib.write_text(replace_once(audio_lib.read_text(), old, new))
    dsp = tree / "crates/larp-hle/src/modules/dsp.rs"
    code = dsp.read_text()
    for child in ("convolution", "fft"):
        module = f"mod {child};"
        code = replace_once(code, module, f'#[path = "dsp/{child}.rs"]\n{module}')
    dsp.write_text(code + '\n#[cfg(test)]\n#[path = "dsp/stream_timing.rs"]\nmod stream_timing;\n')
    shutil.copyfile(ROOT / "stream_timing.rs", dsp.parent / "dsp/stream_timing.rs")


def build(repo, output, role, revision, offline):
    workspace = output / role
    workspace.mkdir()
    tree = workspace / "source"
    tree.mkdir()
    command = ["git", "-C", str(repo)]
    assert subprocess.check_output(command + ["rev-parse", revision], text=True).strip() == revision
    with subprocess.Popen(command + ["archive", revision], stdout=subprocess.PIPE) as git:
        with tarfile.open(fileobj=git.stdout, mode="r|") as tar:
            tar.extractall(tree, filter="data")
        assert git.wait() == 0
    lock_files = ("dsp.rs", "dsp/convolution.rs", "dsp/fft.rs")
    for path in lock_files:
        tracked = "crates/larp-hle/src/modules/" + path
        source = subprocess.check_output(command + ["show", f"{revision}:{tracked}"])
        assert source == (tree / tracked).read_bytes()
    install_fixture(tree)
    env = dict(os.environ)
    env.pop("CARGO_ENCODED_RUSTFLAGS", None)
    env.pop("CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_RUSTFLAGS", None)
    env.update(CARGO_TARGET_DIR=str(workspace / "target"), CARGO_BUILD_JOBS="2", RUSTFLAGS="")
    options = ["cargo", "test", "--release", "--locked", "--no-run", "--message-format=json"]
    if offline:
        options.append("--offline")
    report = subprocess.check_output(options, text=True, cwd=tree / "tools/audio-tests", env=env)
    artifacts = []
    for line in report.splitlines():
        item = json.loads(line)
        if item.get("executable") and item["target"]["name"] == "larp_audio_tests":
            artifacts.append(item["executable"])
    assert len(artifacts) == 1
    shutil.copy2(artifacts[0], output / role / "worker")
    (workspace / "source-sha.txt").write_text(revision + "\n")
    print(role, revision, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    args.output.mkdir()
    for role, revision in (("parent", PARENT), ("head", HEAD)):
        build(args.repo.resolve(), args.output.resolve(), role, revision, args.offline)
