#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Make the exact PR shader and the one-line experimental control."""
import argparse
import difflib
import hashlib
import json
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
HEAD = "7e1d96cdc2730726d36e0b8fe446b0eaceb92a73"
HLSL = "shaders/replace/0aa7934094794dbf.compute.hlsl"
INCLUDE = "shaders/replace/view_heap_layout.hlsli"
TIMED = ("short-g1", "short-g8", "long-g1", "long-g8")
GUARDS = ("snapshot-g1", "snapshot-g4")
TARGET = (
    b"            // A lane's stream can name another lane's destination in the same round.\n"
    b"            AllMemoryBarrierWithGroupSync();\n"
    b"            if (laneActive) {\n"
)
BARRIER = b"            AllMemoryBarrierWithGroupSync();\n"


def revision_file(repo, name):
    return subprocess.check_output(["git", "-C", repo, "show", f"{HEAD}:{name}"])


def hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(repo, dxc, dxv):
    shader_dir = HERE / "shaders"
    shader_dir.mkdir(exist_ok=True)
    head = revision_file(repo, HLSL)
    assert head.count(TARGET) == 1
    control = head.replace(TARGET, TARGET.replace(BARRIER, b""))
    diff = list(difflib.unified_diff(
        head.decode().splitlines(keepends=True), control.decode().splitlines(keepends=True),
        fromfile="head.hlsl", tofile="control.hlsl",
    ))
    assert [line for line in diff[2:] if line.startswith(("-", "+"))] == ["-" + BARRIER.decode()]
    (shader_dir / "control.diff").write_text("".join(diff))
    (shader_dir / "head.hlsl").write_bytes(head)
    (shader_dir / "control.hlsl").write_bytes(control)
    (shader_dir / "view_heap_layout.hlsli").write_bytes(revision_file(repo, INCLUDE))
    (shader_dir / "dxc-version.txt").write_text(subprocess.check_output([dxc, "--version"], text=True))
    print("variant\thlsl_sha256\tdxil_sha256\tdxil_barrier_sites")
    for role, expected in (("head", 5), ("control", 4)):
        hlsl = shader_dir / f"{role}.hlsl"
        dxil = shader_dir / f"{role}.dxil"
        subprocess.run([
            dxc, "-nologo", "-T", "cs_6_6", "-E", "main", "-HV", "2021", "-enable-16bit-types", "-O3",
            "-Qstrip_reflect", "-Qstrip_debug", "-DLARP_VIEW_HEAP_SIZE=1000000u", hlsl, "-Fo", dxil,
        ], check=True)
        validation = subprocess.check_output([dxv, dxil], text=True, stderr=subprocess.STDOUT)
        assert "validation succeeded" in validation.lower()
        (shader_dir / f"{role}.dxv.txt").write_text(validation)
        disassembly = subprocess.check_output([dxc, "-dumpbin", dxil], text=True)
        count = len(re.findall(r"^\s*call void @dx\.op\.barrier\(", disassembly, re.M))
        assert count == expected, (role, count)
        (shader_dir / f"{role}.ll").write_text(disassembly)
        print(f"{role}\t{hash_file(hlsl)}\t{hash_file(dxil)}\t{count}", flush=True)
    rounding_shader = shader_dir / "rounding.dxil"
    subprocess.run([
        dxc, "-nologo", "-T", "cs_6_6", "-E", "main", "-HV", "2021",
        "-enable-16bit-types", "-O3", "-Qstrip_reflect", "-Qstrip_debug",
        HERE / "rounding.hlsl", "-Fo", rounding_shader,
    ], check=True)
    subprocess.run([dxv, rounding_shader], check=True, capture_output=True)
    for rounding in ("nearest", "toward-zero"):
        dest = HERE / f"input-{rounding}"
        with (HERE / f"fixture-{rounding}.log").open("w") as log:
            subprocess.run(["python3", "-B", HERE / "fixture.py", dest, "--rounding", rounding], stdout=log, check=True)
        cases = json.loads((dest / "cases.json").read_text())
        assert all(cases[name]["simultaneous_read_write"] == 0 for name in TIMED)
        assert all(cases[name]["simultaneous_read_write"] > 0 for name in GUARDS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--dxc", default="dxc")
    parser.add_argument("--dxv", default="dxv")
    args = parser.parse_args()
    prepare(args.repo.resolve(), args.dxc, args.dxv)
