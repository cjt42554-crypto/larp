#!/usr/bin/env python3
"""Build matched XMA activation probes in serial, disposable Git archives."""

import argparse
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PIN = "3535caa608a11ef59cd2a14df3d3b118c0566f84"
PATCH = HERE.parent / "idle" / "xma-idle-only-inactive.patch"
PATCH_HASH = "cdb6f39f09ea97fd00ce481584d305b3bae0741e56e921a9840ea7c28ad5740a"
TOOLCHAIN = "1.100.1"
sys.dont_write_bytecode = True


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def edit(path, old, new):
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise ValueError(f"expected one source anchor {old!r}")
    path.write_text(text.replace(old, new), encoding="utf-8")


def build(args):
    os.environ.update(
        RUSTUP_HOME=str(args.rustup_home), RUSTUP_TOOLCHAIN=TOOLCHAIN,
        CARGO_NET_OFFLINE="true", GIT_NO_LAZY_FETCH="1",
    )
    if not list((args.rustup_home / "toolchains").glob(TOOLCHAIN + "-*")):
        raise ValueError(f"Rust {TOOLCHAIN} is missing from the specified rustup home")
    if digest(PATCH) != PATCH_HASH:
        raise ValueError("candidate patch hash differs from the pinned idle-only patch")
    loader = importlib.util.spec_from_file_location("pacing_kit", args.kit / "build.py")
    kit = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(kit)
    assert kit.ARMS["head"] == PIN
    original_prepare = kit.prepare
    root_out = args.out
    mode = "audit" if args.audit else "latency"
    args.toolchain = TOOLCHAIN
    args.offline = True
    # The kit's original decode hooks stay disabled in both probe modes.
    args.latency = False
    if args.audit:
        os.environ["XMA_RESUME_AUDIT"] = "1"
    else:
        os.environ.pop("XMA_RESUME_AUDIT", None)
    for variant in ("control", "candidate") if args.arm == "both" else (args.arm,):
        args.out = root_out / mode / variant
        args.out.mkdir(parents=True, exist_ok=True)
        os.environ["XMA_RESUME_VARIANT"] = variant
        os.environ["TMPDIR"] = str(args.out)
        source_hashes = {}

        def prepare(checkout, latency):
            assert not latency
            audio = checkout / kit.AUDIO
            source_hashes["pinned_audio_sha256"] = digest(audio)
            if variant == "candidate":
                subprocess.run(["git", "apply", "--whitespace=error-all", PATCH], cwd=checkout, check=True)
            source_hashes["unobserved_audio_sha256"] = digest(audio)
            harness, source_hash = original_prepare(checkout, False)
            assert source_hash == source_hashes["unobserved_audio_sha256"]
            # Supply the fixture through the original kit and run the new driver.
            edit(harness / "src/main.rs", "audio::xma_parallel_probe::run()",
                 "audio::xma_parallel_probe::resume::run()")
            probe = audio.with_name("xma_parallel_probe.rs")
            with probe.open("a", encoding="utf-8") as output:
                output.write('\n#[path = "resume.rs"]\npub(crate) mod resume;\n')
            marker = "    publish(context, size, (write + 1) % size, ring);\n"
            edit(audio, marker, marker + "    xma_parallel_probe::resume::after_publish(decoding.get(7));\n")
            if args.audit:
                marker = "                thread.unpark();\n"
                edit(audio, marker, marker + "                xma_parallel_probe::resume::after_unpark(*worker_id);\n")
            audio.with_name("resume.rs").write_bytes((HERE / "resume.rs").read_bytes())
            source_hashes["instrumented_audio_sha256"] = digest(audio)
            source_hashes["instrumented_driver_sha256"] = digest(probe)
            return harness, source_hash

        kit.prepare = prepare
        kit.build(args, "head")
        target = args.target or "host"
        original_name = args.out / f"head-plain-{target}"
        suffix = ".exe" if "windows" in target or os.name == "nt" else ""
        binary = args.out / f"{variant}-{mode}-{target}{suffix}"
        Path(str(original_name) + suffix).rename(binary)
        old_receipt = original_name.with_suffix(".json")
        receipt = json.loads(old_receipt.read_text())
        old_receipt.unlink()
        receipt.update(
            source_hashes, variant=variant, mode=mode, notify_audit=args.audit,
            build_affinity=sorted(os.sched_getaffinity(0)) if sys.platform == "linux" else None,
            resume_patch_sha256=PATCH_HASH, resume_driver_sha256=digest(HERE / "resume.rs"),
            resume_builder_sha256=digest(HERE / "build-resume.py"),
        )
        assert receipt["binary_sha256"] == digest(binary)
        binary.with_suffix(".json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        print(binary, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=lambda path: Path(path).resolve())
    parser.add_argument("repo", type=lambda path: Path(path).resolve())
    parser.add_argument("out", type=lambda path: Path(path).resolve())
    parser.add_argument("--rustup-home", type=lambda path: Path(path).resolve(), required=True)
    parser.add_argument("--target")
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--arm", choices=["both", "control", "candidate"], default="both")
    build(parser.parse_args())
