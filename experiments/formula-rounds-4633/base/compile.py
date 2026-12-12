#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Export and compile the exact public replacement shaders with the same DXC flags."""

from argparse import ArgumentParser
import csv
import difflib
import hashlib
from pathlib import Path
import re
import subprocess

MAIN = "bcb9c89bf91f706fb1e7e35c70c6bd6b1c8559de"
INTRODUCED = "44b6a8dd4f5fefa45e09b46b59cd9b20d0b4fa31"
HEAD = "7e1d96cdc2730726d36e0b8fe446b0eaceb92a73"
SHADER = "shaders/replace/0aa7934094794dbf.compute.hlsl"
INCLUDE = "shaders/replace/view_heap_layout.hlsli"
HEAPS = (1_000_000, 2_097_152)


def revision_file(repo, revision, path):
    return subprocess.check_output(["git", "-C", repo, "show", f"{revision}:{path}"])


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def compile_shader(dxc, dxv, shader, build, heap=None):
    build.parent.mkdir(parents=True, exist_ok=True)
    cmd = [dxc, "-nologo", "-T", "cs_6_6", "-E", "main", "-HV", "2021",
           "-enable-16bit-types", "-O3", "-Qstrip_reflect", "-Qstrip_debug"]
    if heap:
        cmd.append(f"-DLARP_VIEW_HEAP_SIZE={heap}u")
    subprocess.run([*cmd, shader, "-Fo", build], check=True)
    validation = subprocess.check_output([dxv, build], text=True, stderr=subprocess.STDOUT)
    if "validation succeeded" not in validation.lower():
        raise RuntimeError(validation)
    build.with_suffix(".dxv.txt").write_text(validation)
    ir = subprocess.check_output([dxc, "-dumpbin", build], text=True)
    build.with_suffix(".ll").write_text(ir)
    barriers = len(re.findall(r"^\s*call void @dx\.op\.barrier\(", ir, re.M))
    return (build.stat().st_size, sha256(build.read_bytes()), barriers)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--dxc", default="dxc")
    parser.add_argument("--dxv", default="dxv")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "shaders")
    args = parser.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    (out / "dxc-version.txt").write_text(subprocess.check_output([args.dxc, "--version"], text=True))
    source = {tag: revision_file(args.repo, revision, SHADER) for tag, revision in
              (("mainline", MAIN), ("pr", HEAD))}
    assert source["mainline"] == revision_file(args.repo, INTRODUCED, SHADER)
    assert revision_file(args.repo, MAIN, INCLUDE) == revision_file(args.repo, HEAD, INCLUDE)
    diff = difflib.unified_diff(source["mainline"].decode().splitlines(keepends=True),
                                source["pr"].decode().splitlines(keepends=True),
                                fromfile=f"{MAIN}/{SHADER}", tofile=f"{HEAD}/{SHADER}")
    (out / "mainline-pr.diff").write_text("".join(diff))
    rows = []
    for tag, revision, expected_barriers in (("mainline", MAIN, 1), ("pr", HEAD, 5)):
        shader = out / tag / Path(SHADER).name
        shader.parent.mkdir(exist_ok=True)
        shader.write_bytes(source[tag])
        include = revision_file(args.repo, revision, INCLUDE)
        shader.with_name(Path(INCLUDE).name).write_bytes(include)
        for heap in HEAPS:
            build = out / str(heap) / f"{tag}.dxil"
            size, digest, barriers = compile_shader(args.dxc, args.dxv, shader, build, heap)
            assert barriers == expected_barriers, (tag, heap, barriers)
            rows.append((tag, revision, heap, sha256(source[tag]), sha256(include), size, digest, barriers))
    compile_shader(args.dxc, args.dxv, Path(__file__).with_name("rounding.hlsl"), out / "rounding.dxil")
    with (out / "manifest.tsv").open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(("arm", "commit", "heap_size", "hlsl_sha256", "include_sha256",
                         "dxil_bytes", "dxil_sha256", "static_barrier_sites"))
        writer.writerows(rows)


if __name__ == "__main__":
    main()
