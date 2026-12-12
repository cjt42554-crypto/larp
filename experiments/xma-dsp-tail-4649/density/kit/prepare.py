"""Prepare three source-only Rust projects for the #4649 dense convolution experiment."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
HEAD = "f21a0d60205695cc03ee99715e7e8bba13082cec"
MAIN = "6bf24d1fb2da9621ddd9af4710727e5f2d2781ae"
DSP = "crates/larp-hle/src/modules"
CONVOLUTION = "dsp/convolution.rs"
MODULES = ("dsp.rs", CONVOLUTION, "dsp/fft.rs")
ARMS = ("paired-split", "single-split", "single-wrapped")
XMA_TEST = b"    #[test]\n    fn convolution_long_ir_avx2_matches_scalar_on_xma_fixture()"
ENV = {**os.environ, "GIT_NO_LAZY_FETCH": "1"}


def git_file(repo, commit, path):
    return subprocess.check_output(["git", "-C", str(repo), "show", f"{commit}:{path}"], env=ENV)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def apply_patch(source, patch, scratch):
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        path = Path(directory) / "convolution.rs"
        path.write_bytes(source)
        subprocess.run(
            ["patch", "--batch", "--forward", "--fuzz=0", "--silent", str(path)],
            input=patch,
            check=True,
        )
        return path.read_bytes()


def prepare(repo, harness, out):
    archive = {name: git_file(repo, HEAD, f"{DSP}/{name}") for name in MODULES}
    workspace = git_file(repo, MAIN, "Cargo.toml").decode()
    release = workspace.split("[profile.release]", 1)[1].split("[profile.", 1)[0]
    release = "\n".join(line for line in release.splitlines() if line and not line.startswith("#"))
    auxiliary = {name: (harness / name).read_bytes() for name in ("main.rs", "prime.rs", "probe.rs", "run.py")}
    parity = (HERE / "dense-parity.rs").read_bytes()
    if any((out / arm).exists() for arm in ARMS):
        raise ValueError("choose a new output directory for these source projects")
    out.mkdir(parents=True, exist_ok=True)
    for arm in ARMS:
        sources = archive.copy()
        patch = None
        if arm != ARMS[0]:
            patch = (HERE / f"{arm}.patch").read_bytes()
            sources[CONVOLUTION] = apply_patch(sources[CONVOLUTION], patch, out)
        project = out / arm
        module = project / "src" / "modules"
        (module / "dsp").mkdir(parents=True)
        case = sources[CONVOLUTION]
        if case.count(XMA_TEST) != 1:
            raise ValueError("unexpected XMA fixture marker at the pinned head")
        for name, content in sources.items():
            if name == CONVOLUTION:
                content = content.replace(XMA_TEST, b"    #[cfg(any())]\n" + XMA_TEST)
                content += auxiliary["prime.rs"] + parity
            elif name == "dsp.rs":
                content += b"\nmod probe;\npub(crate) use probe::{bench, check, simd_present};\n"
            (module / name).write_bytes(content)
        (module / "dsp" / "probe.rs").write_bytes(auxiliary["probe.rs"])
        (project / "src" / "main.rs").write_bytes(auxiliary["main.rs"])
        (project / "Cargo.toml").write_text(
            '[package]\nname = "dsp-probe"\nversion = "0.0.0"\nedition = "2024"\n'
            f"[profile.release]\n{release}\n",
            encoding="utf-8",
        )
        receipt = {
            "base": HEAD,
            "profile_source": MAIN,
            "arm": arm,
            "patch_sha256": digest(patch) if patch else None,
            "source_sha256": {name: digest(data) for name, data in sources.items()},
            "harness_sha256": {name: digest(data) for name, data in auxiliary.items()},
            "parity_test_sha256": digest(parity),
        }
        (project / "source.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        print(f"Prepared {project}")
    shutil.copyfile(harness / "run.py", out / "frozen-run.py")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="local Git repository containing both pinned commits")
    parser.add_argument("harness", type=Path, help="the frozen DSP harness with build inputs and run.py")
    parser.add_argument("out", type=Path, help="new directory for the three source projects")
    args = parser.parse_args()
    prepare(args.repo, args.harness, args.out.resolve())


if __name__ == "__main__":
    main()
