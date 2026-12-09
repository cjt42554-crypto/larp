"""Run the exact XApu fixture twice with generated and fixed PCM inputs."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


EVIDENCE = "01ec56a39e70f1568ec3a61307ee162be6026cde"
MANIFEST_SHA = "098684397e47cbe7ee61190a1b5ac9696386d8f5650432aacde65c111c30113a"
PACKAGE = Path("experiments/xapu-pitch-3794")
ROLES = ("baseline", "disabled", "enabled")
MODES = ("generated", "fixed")


def prepare(package, upstream, out, probe):
    cmd = [sys.executable, str(package / "prepare.py"), str(upstream), str(out)]
    if probe:
        cmd.append("--probe")
    subprocess.run(cmd, check=True)


def verify_package(package):
    manifest = package / "SHA256SUMS"
    assert sha256(manifest.read_bytes()).hexdigest() == MANIFEST_SHA, "changed evidence manifest"
    names = {Path("SHA256SUMS")}
    for line in manifest.read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        name = Path(name)
        assert not name.is_absolute() and ".." not in name.parts
        assert sha256((package / name).read_bytes()).hexdigest() == digest, name
        names.add(name)
    assert {f.relative_to(package) for f in package.rglob("*") if f.is_file()} == names


def build(source, target_dir, data, target, role, offline):
    env = os.environ.copy()
    env["CARGO_TARGET_DIR"] = str(target_dir)
    env["CARGO_TERM_COLOR"] = "never"
    cmd = [
        "cargo", "test", "--locked", "--release", "--target", target, "--no-run",
        "--message-format=json", "--manifest-path", str(source / "Cargo.toml"),
    ]
    if offline:
        cmd.append("--offline")
    build_result = subprocess.run(cmd, env=env, capture_output=True, text=True)
    (data / f"build-{role}.log").write_text(build_result.stderr, encoding="utf-8", newline="\n")
    print(build_result.stderr, end="", flush=True)
    build_result.check_returncode()
    artifacts = (json.loads(line) for line in build_result.stdout.splitlines())
    [exe] = [
        Path(event["executable"])
        for event in artifacts
        if event["reason"] == "compiler-artifact"
        and event["profile"]["test"]
        and event["target"]["name"] == "larp_xapu_pitch_probe"
        and event["executable"] is not None
    ]
    print(f"XAPU_FIXTURE_EXECUTABLE {role} SHA256 {sha256(exe.read_bytes()).hexdigest()}", flush=True)
    return exe


def test(exe, data, role, mode, wine):
    result = data / role / mode
    result.mkdir(parents=True)
    env = os.environ.copy()
    env.pop("LARP_XAPU_PITCH_PROBE", None)
    if role == "enabled":
        env["LARP_XAPU_PITCH_PROBE"] = "1"
    env["XAPU_TONE_FIXTURE"] = mode
    cmd = [str(exe), "apu::synthetic_pitch", "--test-threads=1", "--nocapture"]
    if wine:
        assert Path(env["WINEPREFIX"], "dosdevices/z:").resolve() == Path("/")
        env["XAPU_TONE_BITS_DIR"] = "Z:" + str(result).replace("/", "\\")
        cmd.insert(0, str(wine))
    else:
        env["XAPU_TONE_BITS_DIR"] = str(result)
    run = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    (result / "test.log").write_text(run.stdout, encoding="utf-8", newline="\n")
    print(f"{role}/{mode}\n{run.stdout}", flush=True)
    run.check_returncode()
    assert re.search(r"test result: ok\. 4 passed; 0 failed;", run.stdout), "four tests did not run"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, help="checkout containing the immutable evidence commit")
    parser.add_argument("upstream", type=Path, help="checkout containing the pinned implementation")
    parser.add_argument("out", type=Path, help="empty output location")
    parser.add_argument("--wine", type=Path, help="Wine executable for the Windows GNU target")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    upstream, out = args.upstream.resolve(), args.out.resolve()
    data = out / "data"
    data.mkdir(parents=True)
    target = "x86_64-pc-windows-gnu" if args.wine else "x86_64-pc-windows-msvc"
    host = subprocess.check_output(["rustc", "-Vv"], text=True)
    if args.wine:
        assert sys.platform == "linux" and "host: x86_64-unknown-linux-gnu" in host
    else:
        assert sys.platform == "win32" and f"host: {target}" in host
    (data / "toolchain.log").write_text(f"target: {target}\n{host}", encoding="utf-8", newline="\n")
    print(host, end="", flush=True)
    archive = out / "fixture.tar"
    subprocess.run(
        ["git", "-C", str(args.evidence), "-c", "core.autocrlf=false", "archive", "--format=tar", f"--output={archive}", EVIDENCE, PACKAGE.as_posix()],
        check=True,
    )
    shutil.unpack_archive(archive, out)
    package = out / PACKAGE
    verify_package(package)
    patch = out / "input-control.patch"
    patch.write_bytes(Path(__file__).with_name(patch.name).read_bytes().replace(b"\r\n", b"\n"))
    subprocess.run(["git", "apply", "--check", str(patch)], cwd=package, check=True)
    subprocess.run(["git", "apply", str(patch)], cwd=package, check=True)
    for name, probe, roles in (
        ("base", False, ("baseline",)),
        ("candidate", True, ("disabled", "enabled")),
    ):
        source = out / name
        prepare(package, upstream, source, probe)
        exe = build(source, out / "target", data, target, name, args.offline)
        for role in roles:
            for mode in MODES:
                test(exe, data, role, mode, args.wine)


if __name__ == "__main__":
    main()
