"""Build the two pinned DSP sources in a dependency-free release harness."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parent
PINS = {
    "main": "6bf24d1fb2da9621ddd9af4710727e5f2d2781ae",
    "pr4649": "f21a0d60205695cc03ee99715e7e8bba13082cec",
}
DSP = "crates/larp-hle/src/modules/dsp"
FILES = (f"{DSP}.rs", f"{DSP}/convolution.rs", f"{DSP}/fft.rs", "Cargo.toml")
SKIP_XMA = "    #[test]\n    fn convolution_long_ir_avx2_matches_scalar_on_xma_fixture()"


def pinned_sources(repo, commit, env):
    archive = subprocess.check_output(
        ["git", "-C", str(repo), "archive", commit, *FILES], env=env,
    )
    with tarfile.open(fileobj=io.BytesIO(archive)) as source:
        return {name: source.extractfile(name).read() for name in FILES}


def cargo_executable(command, operation, options, env):
    cargo = subprocess.run(
        [*command, *operation, *options, "--message-format=json"], env=env, stdout=subprocess.PIPE,
    )
    executables = []
    for line in cargo.stdout.splitlines():
        entry = json.loads(line)
        if entry["reason"] == "compiler-message":
            rendered = entry["message"]["rendered"]
            if rendered:
                print(rendered, end="", flush=True)
        if entry["reason"] == "compiler-artifact" and entry.get("executable"):
            executables.append(Path(entry["executable"]))
    cargo.check_returncode()
    (executable,) = executables
    return executable


def build(args, label, commit, command, env):
    sources = pinned_sources(args.repo, commit, env)
    with tempfile.TemporaryDirectory(prefix=f"dsp-{label}-", dir=args.scratch) as scratch:
        work = Path(scratch)
        dsp = work / "src" / "modules" / "dsp"
        dsp.mkdir(parents=True)
        for name, data in sources.items():
            if name != "Cargo.toml":
                (dsp.parent / name.removeprefix(f"{DSP.rsplit('/', 1)[0]}/")).write_bytes(data)

        # Keep the production module and dependency-free tests. The PR's XMA
        # decode fixture needs a different crate and is outside this comparison.
        if label == "pr4649":
            path = dsp / "convolution.rs"
            content = path.read_bytes()
            marker = SKIP_XMA.encode()
            assert content.count(marker) == 1
            path.write_bytes(content.replace(marker, b"    #[cfg(any())]\n" + marker))
        with (dsp / "convolution.rs").open("ab") as file:
            file.write((ROOT / "prime.rs").read_bytes())
        with dsp.with_suffix(".rs").open("ab") as file:
            file.write(b"\nmod probe;\npub(crate) use probe::{bench, check, simd_present};\n")
        shutil.copyfile(ROOT / "main.rs", work / "src" / "main.rs")
        shutil.copyfile(ROOT / "probe.rs", dsp / "probe.rs")

        # Both binaries use the pinned main release profile.
        profile = args.main_profile
        manifest = work / "Cargo.toml"
        manifest.write_text(
            '[package]\nname = "dsp-probe"\nversion = "0.0.0"\nedition = "2024"\n'
            f"[profile.release]{profile}",
            encoding="utf-8",
        )
        build_env = {**env, "CARGO_TARGET_DIR": str(work / "target")}
        options = ["--release", "--offline", "--manifest-path", str(manifest)]
        if args.target:
            options += ["--target", args.target]
        binary_paths = [
            cargo_executable(command, ["build"], options, build_env),
            cargo_executable(command, ["test", "--no-run"], options, build_env),
        ]
        hashes = {}
        for name, binary in zip((label, f"{label}-tests"), binary_paths):
            suffix = ".exe" if binary.suffix == ".exe" else ""
            destination = args.out / f"{name}{suffix}"
            shutil.copy2(binary, destination)
            hashes[destination.name] = hashlib.sha256(destination.read_bytes()).hexdigest()
            print(f"Built {destination}", flush=True)

    return {
        "commit": commit,
        "source_sha256": {name: hashlib.sha256(data).hexdigest() for name, data in sources.items()},
        "binary_sha256": hashes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="local repository with both pinned commits")
    parser.add_argument("out", type=Path, help="directory for executables and build provenance")
    parser.add_argument("--scratch", type=Path, help="parent of temporary single-arm Cargo projects")
    parser.add_argument("--cargo", default="cargo")
    parser.add_argument("--target", help="optional Cargo target triple")
    args = parser.parse_args()
    args.repo = args.repo.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    args.out = args.out.resolve()
    if args.scratch:
        args.scratch = args.scratch.resolve(strict=True)
    env = {**os.environ, "CARGO_NET_OFFLINE": "true", "GIT_NO_LAZY_FETCH": "1"}
    command = [args.cargo]
    main_cargo = pinned_sources(args.repo, PINS["main"], env)["Cargo.toml"].decode()
    release_profile = main_cargo.split("[profile.release]", 1)[1].split("[profile.", 1)[0]
    assignments = (line for line in release_profile.splitlines() if line and not line.startswith("#"))
    args.main_profile = "\n" + "\n".join(assignments) + "\n"
    receipt = {
        "cargo": subprocess.check_output([*command, "--version"], env=env, text=True).strip(),
        "target": args.target or "host",
        "rustflags": env.get("RUSTFLAGS", ""),
        "encoded_rustflags": env.get("CARGO_ENCODED_RUSTFLAGS", ""),
        "release_profile": args.main_profile.strip(),
        "harness_sha256": {
            name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for name in ("build.py", "main.rs", "prime.rs", "probe.rs", "run.py")
        },
        "variants": {
            label: build(args, label, commit, command, env) for label, commit in PINS.items()
        },
    }
    (args.out / "build.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
