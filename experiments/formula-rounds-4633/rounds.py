#!/usr/bin/env python3
"""Prepare exact PR-versus-candidate replay directories and validate their DXIL."""

from argparse import ArgumentParser
import csv
import difflib
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
VARIANTS = ("join", "ping", "ping-join", "rolling", "rolling-full", "rolling-first")
COUNT_BLOCK = """        if (thread == 0) sharedMaxOperations = 0;
        AllMemoryBarrierWithGroupSync();
        InterlockedMax(sharedMaxOperations, operations);
        AllMemoryBarrierWithGroupSync();
"""

def shader_source(baseline, tag):
    assert baseline.count(COUNT_BLOCK) == 1
    loop = '    for (uint round = 0; round < header.w; ++round) {\n'
    first = '        AllMemoryBarrierWithGroupSync();\n'
    slots = '        for (uint i = 0; i < sharedMaxOperations; ++i) {'
    assert baseline.count(loop + first) == 1 and baseline.count(slots) == 1
    code = baseline
    if tag in ('rolling', 'rolling-full', 'rolling-first'):
        before = """    // Initialize the count and make the cache and backing seed visible.
    if (thread == 0) sharedMaxOperations = 0;
    AllMemoryBarrierWithGroupSync();
"""
        code = code.replace(loop+first, before+loop)
        count = """        InterlockedMax(sharedMaxOperations, operations);
        GroupMemoryBarrierWithGroupSync();
        uint slots = sharedMaxOperations;
        // An empty round leaves zero in the counter. All lanes must consume
        // it before the next round starts raising the count again.
        if (slots == 0) GroupMemoryBarrierWithGroupSync();
        for (uint i = 0; i < slots; ++i) {"""
        if tag == 'rolling-full':
            count = count.replace('GroupMemoryBarrier', 'AllMemoryBarrier')
        if tag == 'rolling-first':
            count = count.replace('        InterlockedMax(', '''        if ((thread == 0 || lane == 0) && operations != 0)
            InterlockedMax(''')
        code = code.replace(COUNT_BLOCK + slots, count)
        body = """            AllMemoryBarrierWithGroupSync();
            if (laneActive) {"""
        assert code.count(body) == 1
        code = code.replace(body, """            AllMemoryBarrierWithGroupSync();
            // All lanes have captured the bound before publishing the first
            // slot. Its write barrier also publishes zero for the next round.
            if (thread == 0 && i == 0) sharedMaxOperations = 0;
            if (laneActive) {""")
    elif tag.startswith('ping'):
        code = code.replace('groupshared uint sharedMaxOperations;', 'groupshared uint sharedMaxOperations[2];')
        code = code.replace(loop+first,loop+"""        // The other counter is still in use when an empty round ends.
        // Two rounds apart there is a full intervening rendezvous.
        uint side = round & 1;
        if (thread == 0) sharedMaxOperations[side] = 0;
        AllMemoryBarrierWithGroupSync();
""")
        code = code.replace(COUNT_BLOCK+slots, """        InterlockedMax(sharedMaxOperations[side], operations);
        GroupMemoryBarrierWithGroupSync();
        uint slots = sharedMaxOperations[side];
        for (uint i = 0; i < slots; ++i) {""")
    elif tag=='join':
        code=code.replace(slots,"""        uint slots = sharedMaxOperations;
        for (uint i = 0; i < slots; ++i) {""")
    else:
        raise ValueError(tag)
    if tag.endswith('join'):
        tail = """            // Every lane reaches this barrier, including lanes past the end of their stream.
            // The next operation slot may read values written by another lane here.
            AllMemoryBarrierWithGroupSync();"""
        update = """            // The next round starts with this same full-group fence, even for
            // an empty round. Only private loop counters change in between.
            if (i + 1 < slots || round + 1 == header.w)
                AllMemoryBarrierWithGroupSync();"""
        assert code.count(tail) == 1
        code=code.replace(tail,update)
    return code


def dxil_shape(ir, tag):
    if tag.startswith('rolling'):
        expected = [11,11,11,11,11] if tag == 'rolling-full' else [11,9,9,11,11]
    else:
        expected = [11,9,11,11] if tag.startswith('ping') else [11,11,11,11,11]
    barriers = [int(m) for m in re.findall(r"^\s*call void @dx\.op\.barrier\(i32 80, i32 (\d+)\)", ir, re.M)]
    assert barriers == expected, (tag, barriers)
    atomics = re.findall(r"^.*atomicrmw umax i32 addrspace\(3\).*seq_cst", ir, re.M)
    assert len(atomics) == 1 and "sharedMaxOperations" in ir
    maximums = re.findall(r"^.*call i32 @dx\.op\.waveActiveOp\.i32\(", ir, re.M)
    firsts = re.findall(r"^.*call i1 @dx\.op\.waveIsFirstLane\(", ir, re.M)
    wave_used = tag in ("wave", "wave-scoped")
    assert len(maximums) == len(firsts) == wave_used
    if wave_used:
        result = maximums[0].strip().split(" = ")[0]
        assert "i32 " + result + " seq_cst" in atomics[0]
        before, leave = maximums[0], firsts[0]
        assert ir.index(before) < ir.index(leave) < ir.index(atomics[0])
    assert "; NumThreads=(1024,1,1)" in ir and f"; NumBytesGroupSharedMemory: {16392 if tag.startswith('ping') else 16388}" in ir
    bindings = ir.split("; Resource Bindings:\n", 1)[1].split("target datalayout", 1)[0]
    return (",".join(map(str, barriers)), len(maximums), len(firsts), bindings)


def prepare(replay, repo, dxc, dxv, destination):
    # The earlier run's fixture sources live outside this experiment.
    sys.dont_write_bytecode = True
    sys.path.append(str(replay))
    from compile import (HEAD, HEAPS, INCLUDE, MAIN, SHADER, compile_shader,
                         revision_file, sha256)
    from mixed_width import make_fixture

    baseline = revision_file(repo, HEAD, SHADER).decode("utf-8")
    main = revision_file(repo, MAIN, SHADER).decode("utf-8")
    assert "sharedMaxOperations" not in main and "WaveActiveMax" not in main
    include = revision_file(repo, HEAD, INCLUDE)
    launcher = (replay / "run.sh").read_text()
    values_line = next(line for line in launcher.splitlines() if line.startswith("    values)"))
    launcher = launcher.replace(values_line, values_line + '\n    mixed-width) cases=(mixed-width-g1) ;;\n    split-width) cases=(split-width-g1) ;;')
    stage_hint = "supply probe, values, diagnostic, forward or reverse"
    assert stage_hint in launcher
    launcher = launcher.replace(stage_hint, "supply probe, values, mixed-width, split-width, diagnostic, forward or reverse")
    artifacts = destination / "compiled"
    artifacts.mkdir(parents=True, exist_ok=True)
    versions = {tag: shader_source(baseline, tag) for tag in VARIANTS}
    (artifacts / "dxc-version.txt").write_text(subprocess.check_output([dxc, "--version"], text=True))
    rows, manifests, bindings_by_heap = [], {}, {}
    for tag, source in {"baseline": baseline, **versions}.items():
        source_dir = artifacts / tag
        source_dir.mkdir(exist_ok=True)
        shader = source_dir / Path(SHADER).name
        shader.write_text(source)
        shader.with_name(Path(INCLUDE).name).write_bytes(include)
        if tag != "baseline":
            patch = difflib.unified_diff(baseline.splitlines(keepends=True), source.splitlines(keepends=True),
                                         fromfile=f"a/{SHADER}", tofile=f"b/{SHADER}")
            (destination / f"{tag}.patch").write_text("".join(patch).replace("\n \n", "\n\n"))
        for heap in HEAPS:
            binary = artifacts / str(heap) / f"{tag}.dxil"
            size, digest, count = compile_shader(dxc, dxv, shader, binary, heap)
            scopes, wave_max, first_lane, bindings = dxil_shape(binary.with_suffix(".ll").read_text(), tag)
            if tag == "baseline":
                bindings_by_heap[heap] = bindings
            else:
                assert bindings == bindings_by_heap[heap], (tag, heap, bindings)
            revision = HEAD if tag == "baseline" else f"{HEAD}+{tag}"
            manifests[tag, heap] = (revision, heap, sha256(shader.read_bytes()), sha256(include), size, digest, count)
            rows.append((tag, heap, size, digest, scopes, wave_max, first_lane, 1))
    manifest_columns = ("arm", "commit", "heap_size", "hlsl_sha256", "include_sha256",
                        "dxil_bytes", "dxil_sha256", "static_barrier_sites")
    with (destination / "dxil-audit.tsv").open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(("variant", "heap_size", "dxil_bytes", "dxil_sha256", "barrier_modes",
                         "wave_active_umax_sites", "wave_is_first_lane_sites", "groupshared_umax_sites"))
        writer.writerows(rows)

    for variant in VARIANTS:
        comparison = destination / variant
        shader_dir = comparison / "shaders"
        shader_dir.mkdir(parents=True, exist_ok=True)
        for name in ("formula.exe", "fixture.py", "rounding.py", "verify.py"):
            shutil.copy2(replay / name, comparison)
        (comparison / "run.sh").write_text(launcher)
        shutil.copy2(replay / "shaders/rounding.dxil", shader_dir)
        for rounding in ("nearest", "toward-zero"):
            input_dir = comparison / f"input-{rounding}"
            shutil.copytree(replay / input_dir.name, input_dir, dirs_exist_ok=True)
            make_fixture(input_dir / "mixed-width-g1.bin")
            subprocess.run([sys.executable, "-B", ROOT / "split_width.py", "--replay", replay,
                            "generate", input_dir], stdout=subprocess.DEVNULL, check=True)
        # These legacy slot names let the existing runner and verifier retain their exact protocol.
        with (shader_dir / "manifest.tsv").open("w", newline="") as stream:
            writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
            writer.writerow(manifest_columns)
            for heap in HEAPS:
                compiled = shader_dir / str(heap)
                compiled.mkdir(exist_ok=True)
                for arm, tag in (("mainline", "baseline"), ("pr", variant)):
                    shutil.copy2(artifacts / str(heap) / f"{tag}.dxil", compiled / f"{arm}.dxil")
                    writer.writerow((arm, *manifests[tag, heap]))
        (comparison / "arms.tsv").write_text(f"runner_arm\tmeaning\nmainline\t{HEAD}\npr\t{variant}\n")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--replay", type=Path, default=ROOT.parent / "formula-mainline")
    parser.add_argument("--out", type=Path, default=ROOT)
    parser.add_argument("--dxc", default="dxc")
    parser.add_argument("--dxv", default="dxv")
    args = parser.parse_args()
    prepare(args.replay.resolve(), args.repo.resolve(), args.dxc, args.dxv, args.out)
