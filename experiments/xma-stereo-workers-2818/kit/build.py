#!/usr/bin/env python3
"""Build the audio-only probe in disposable extracts of the pinned commits."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile


ARMS = {
    "base": "3c34ea6766d01a0a26b62dc8885d373018df0b37",
    "head": "f4fa1c2935aa227a7937ca6d2d63e1b0e887b33c",
}
BUNDLE = Path(__file__).resolve().parent
AUDIO = "crates/larp-hle/src/modules/audio.rs"
TOOLS = "tools/audio-tests"
WINDOWS_GUARD = (
    '#[cfg(windows)]\n'
    'compile_error!("On Windows, run cargo test -p larp-hle modules::audio instead");\n\n'
)
DEPENDENCIES = """
[target.'cfg(target_os = "linux")'.dependencies]
libc = "=0.2.191"

[target.'cfg(windows)'.dependencies]
windows-sys = { version = "=0.61.2", features = [
    "Win32_Foundation",
    "Win32_System_Diagnostics_ToolHelp",
    "Win32_System_Memory",
    "Win32_System_ProcessStatus",
    "Win32_System_Threading",
] }
"""


def replace_once(contents, marker, replacement):
    if contents.count(marker) != 1:
        raise ValueError(f"expected one source anchor: {marker!r}")
    return contents.replace(marker, replacement)


def prepare(checkout, latency):
    root = checkout / "Cargo.toml"
    original = root.read_text()
    members = re.search(r"(?m)^members = \[.*\]$", original)[0]
    root.write_text(replace_once(original, members, 'members = ["crates/larp-formats"]'))

    harness = checkout / TOOLS
    manifest = harness / "Cargo.toml"
    features = replace_once(manifest.read_text(), "diagnostics = []\n", "diagnostics = []\nprobe-latency = []\n")
    manifest.write_text(features + DEPENDENCIES)
    shim = harness / "src/lib.rs"
    main = replace_once(shim.read_text(), WINDOWS_GUARD, "")
    (harness / "src/main.rs").write_text(main + "\nfn main() { audio::xma_parallel_probe::run(); }\n")
    shim.unlink()

    audio = checkout / AUDIO
    upstream = audio.read_bytes()
    contents = upstream.decode()
    if latency:
        for marker, extra in (
            (
                "    if let Err(e) = decoder.decode(&voice.frame_buf, frame.bits, &mut voice.scratch) {",
                "    xma_parallel_probe::timing::before_decode(context.get(7));\n",
            ),
            (
                "    publish(context, size, (write + 1) % size, ring);\n",
                "    xma_parallel_probe::timing::after_publish(decoding.get(7));\n",
            ),
        ):
            replacement = extra + marker if "before_decode" in extra else marker + extra
            contents = replace_once(contents, marker, replacement)
    attached = '\n#[path = "xma_parallel_probe.rs"]\npub(crate) mod xma_parallel_probe;\n'
    audio.write_bytes((contents + attached).encode())
    if not latency and audio.read_bytes() != upstream + attached.encode():
        raise ValueError("unexpected change to the uninstrumented audio module")
    files = ["active-stereo.hex", "metrics.rs", "probe.rs"]
    if latency:
        files.append("timing.rs")
    for name in files:
        filename = "xma_parallel_probe.rs" if name == "probe.rs" else name
        shutil.copyfile(BUNDLE / name, audio.parent / filename)
    return harness, hashlib.sha256(upstream).hexdigest()


def build(args, arm):
    commit = ARMS[arm]
    archive = subprocess.check_output([
        "git", "-C", str(args.repo), "archive", commit,
        "Cargo.toml", "crates/larp-formats", TOOLS, AUDIO,
    ])
    kind = "latency" if args.latency else "plain"
    target = args.target or "host"
    name = f"{arm}-{kind}-{target}"
    with tempfile.TemporaryDirectory(dir=args.out, prefix=".extract-") as temp:
        checkout = Path(temp)
        with tarfile.open(fileobj=io.BytesIO(archive)) as source:
            source.extractall(checkout, filter="data")
        harness, audio_sha = prepare(checkout, args.latency)
        env = os.environ.copy()
        env.update(
            XMA_PROBE_COMMIT=commit,
            XMA_PROBE_ARM=arm,
            XMA_PROBE_TARGET=target,
            CARGO_TARGET_DIR=str(checkout / "target"),
            CARGO_INCREMENTAL="0",
            CARGO_PROFILE_RELEASE_DEBUG="0",
        )
        cargo = ["cargo", f"+{args.toolchain}"]
        command = cargo + ["build", "--release", "-j", "1", "--bin", "larp-audio-tests"]
        if args.offline:
            command.append("--offline")
        if args.target:
            command.extend(["--target", args.target])
        if args.latency:
            command.extend(["--features", "probe-latency"])
        subprocess.run(command, cwd=harness, env=env, check=True)
        build_dir = checkout / "target"
        if args.target:
            build_dir /= args.target
        windows = ("windows" in args.target) if args.target else os.name == "nt"
        suffix = ".exe" if windows else ""
        binary = args.out / (name + suffix)
        shutil.copy2(build_dir / "release" / ("larp-audio-tests" + suffix), binary)
        rustc = subprocess.check_output(["rustc", f"+{args.toolchain}", "-vV"], text=True)
        receipt = {
            "arm": arm,
            "commit": commit,
            "latency_hooks": args.latency,
            "build_target": target,
            "upstream_audio_sha256": audio_sha,
            "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
            "cargo_lock_sha256": hashlib.sha256((harness / "Cargo.lock").read_bytes()).hexdigest(),
            "fixture_sha256": hashlib.sha256((BUNDLE / "active-stereo.hex").read_bytes()).hexdigest(),
            "probe_sha256": {
                source: hashlib.sha256((BUNDLE / source).read_bytes()).hexdigest()
                for source in ("build.py", "probe.rs", "metrics.rs", "timing.rs")
                if args.latency or source != "timing.rs"
            },
            "rustc": rustc.strip().splitlines(),
        }
        (args.out / f"{name}.json").write_text(json.dumps(receipt, indent=2) + "\n")
        print(binary, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=lambda path: Path(path).resolve())
    parser.add_argument("out", type=lambda path: Path(path).resolve())
    parser.add_argument("--arm", choices=["base", "head", "both"], default="both")
    parser.add_argument("--target", help="Cargo target triple")
    parser.add_argument("--toolchain", default="1.100.1")
    parser.add_argument("--latency", action="store_true")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for arm in ARMS if args.arm == "both" else [args.arm]:
        build(args, arm)


if __name__ == "__main__":
    main()
