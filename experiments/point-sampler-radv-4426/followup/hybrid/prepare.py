#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Assemble synthetic GFX10 shaders and install them in isolated snapshots."""

import argparse
from pathlib import Path
import re
import subprocess
import tarfile

from replace import TARGET, apply


HERE = Path(__file__).resolve().parent
PIN = "e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad"
FIXTURE = Path("crates/larp-shader/src/emit/buffer_tests.rs")


def install_tests(dest):
    tests = dest / FIXTURE
    old = tests.read_text()
    edits = (
        ("mod gpu {\n", "mod gpu {\n    mod mip_timing;\n    mod mip_hybrid_check;\n"),
        ("        Texture { width: u32, levels: u16 },\n",
         "        Texture { width: u32, levels: u16 },\n        SignedProbe { width: u32, levels: u16 },\n"),
        ("                    TestView::Texture { width, levels } => {",
         "                    TestView::Texture { width, levels } | TestView::SignedProbe { width, levels } => {"),
        ("                                q.cast::<f32>().add(x as usize).write(x as f32);",
         "                                let mark = if matches!(t.view, TestView::SignedProbe { .. }) { 65536 } else { 0 };\n"
         "                                q.cast::<f32>().add(x as usize).write((x + mark) as f32);"),
    )
    for before, after in edits:
        assert old.count(before) == 1, before
        old = old.replace(before, after)
    tests.write_text(old)
    fixtures = tests.with_suffix("") / "gpu"
    fixtures.mkdir(parents=True, exist_ok=True)
    for name in ("mip_timing.rs", "mip_hybrid_check.rs"):
        (fixtures / name).write_bytes((HERE / name).read_bytes())


def assembly(taps):
    output = [
        ".text",
        "s_mov_b32 s5, 0",
        "s_mov_b32 s7, 0",
        "s_load_dwordx4 s[12:15], s[4:5], 0",
        "s_load_dwordx8 s[16:23], s[6:7], s3",
        "s_waitcnt lgkmcnt(0)",
        # Immediate normalized point sampler, clamp, no bias, available LOD [0, 2].
        "s_mov_b32 s24, 0x92",
        "s_mov_b32 s25, 0x200000",
        "s_mov_b32 s26, 0x04000000",
        "s_mov_b32 s27, 0x80",
        # 64 lanes per workgroup, one disjoint output record per lane.
        "v_mov_b32_e32 v7, s8",
        "v_lshlrev_b32_e32 v7, 6, v7",
        "v_add_nc_u32_e32 v7, v0, v7",
        f"v_lshlrev_b32_e32 v8, {2 if taps == 1 else 3}, v7",
        "v_and_b32_e32 v9, 63, v7",
        "v_lshrrev_b32_e32 v10, 6, v7",
        "v_and_b32_e32 v10, 31, v10",
        "v_add_nc_u32_e32 v9, 1, v9",
        "v_add_nc_u32_e32 v10, 1, v10",
        "v_cvt_f32_u32_e32 v1, v9",
        "v_cvt_f32_u32_e32 v2, v10",
        "v_mul_f32_e32 v1, s0, v1",
        "v_mul_f32_e32 v2, s1, v2",
        "v_mov_b32_e32 v3, s2",
    ]
    if taps == 4:
        output += [
            "v_add_nc_u32_e32 v9, 1, v9",
            "v_add_nc_u32_e32 v10, 1, v10",
            "v_cvt_f32_u32_e32 v4, v9",
            "v_cvt_f32_u32_e32 v5, v10",
            "v_mul_f32_e32 v4, s0, v4",
            "v_mul_f32_e32 v5, s1, v5",
        ]
    for register, address in enumerate(["v[1:3]", "[v4, v2, v3]", "[v1, v5, v3]", "[v4, v5, v3]"][:taps], 11):
        output.append(f"image_sample_l v{register}, {address}, s[16:23], s[24:27] dmask:0x1 dim:SQ_RSRC_IMG_2D")
    output.append("s_waitcnt vmcnt(0)")
    if taps == 1:
        output.append("buffer_store_dword v11, v8, s[12:15], 0 offen")
    else:
        output += [
            "v_min_f32_e32 v15, v11, v12",
            "v_min_f32_e32 v16, v13, v14",
            "v_min_f32_e32 v15, v15, v16",
            "v_max_f32_e32 v16, v11, v12",
            "v_max_f32_e32 v17, v13, v14",
            "v_max_f32_e32 v16, v16, v17",
            "buffer_store_dwordx2 v[15:16], v8, s[12:15], 0 offen",
        ]
    return "\n".join(output + ["s_endpgm", ""])


def assemble(work, clang):
    work.mkdir(exist_ok=True)
    for wave in (32, 64):
        for taps in (1, 4):
            src = work / f"tap{taps}-wave{wave}.s"
            src.write_text(assembly(taps))
            listing = subprocess.check_output([
                clang, "-cc1as", "-triple", "amdgcn-amd-amdhsa", "-target-cpu", "gfx1036",
                "-target-feature", f"+wavefrontsize{wave}", "-show-encoding", "-filetype", "asm", str(src), "-o", "-",
            ], text=True)
            src.with_suffix(".encoding.txt").write_text(listing)
            assert listing.count("image_sample_l ") == taps
            fields = re.findall(r"encoding: \[([^\]]+)\]", listing)
            src.with_suffix(".gcn").write_bytes(bytes(int(field, 16) for row in fields for field in row.split(",")))


def prepare(repo, variant):
    dest = HERE / f"source-{variant}"
    dest.mkdir()
    with subprocess.Popen(["git", "-C", str(repo), "archive", PIN], stdout=subprocess.PIPE) as source:
        with tarfile.open(fileobj=source.stdout, mode="r|") as tree:
            tree.extractall(dest, filter="data")
        assert source.wait() == 0
    install_tests(dest)
    lower = dest / TARGET
    text = apply(lower.read_text())
    if variant == "hybrid":
        helper = "    fn rounded_point_coordinate(&mut self, coord: V, dimension: V) -> V {"
        assert text.count(helper) == 1
        text = text.replace(helper, helper.replace("point_coordinate(", "point_coordinate_integer("))
        insertion = "    /// Use the center of the n.8 point-sampling cell"
        assert text.count(insertion) == 1
        text = text.replace(insertion, (HERE / "hybrid-helper.rs").read_text() + "\n" + insertion)
        old_continuation = """                    let n = self.s.m.extract(c, d, k as u32);
                    *slot = self.rounded_point_coordinate(*slot, n);
                }
            }
            let mut args = vec![h, sh];"""
        new_continuation = old_continuation.replace("extract(c,", "extract(self.cur,")
        new_continuation = new_continuation.replace("            let mut args", "            let c = self.cur;\n            let mut args")
        assert text.count(old_continuation) == 1
        text = text.replace(old_continuation, new_continuation)
        channels = "        let channels: Vec<u32> = if op == 73 {"
        assert text.count(channels) == 1
        text = text.replace(channels, "        let c = self.cur;\n" + channels)
    lower.write_text(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--clang", default="clang-21")
    args = parser.parse_args()
    assemble(HERE / "guest", args.clang)
    for role in ("signed", "hybrid"):
        prepare(args.repo.resolve(), role)
