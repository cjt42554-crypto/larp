#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare an isolated copy of a pinned Larp sampler replay."""

import argparse
from pathlib import Path
import subprocess
import tarfile


PARENT = "dd35cab6e9cf743085a9e9ea82806a4a6f2e0303"
MERGED = "d2a4b68a1e474bbfcee51f5a15c2d481c7d34416"
MAIN = "e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad"
REVISIONS = {"parent": PARENT, "merged": MERGED, "main": MAIN, "center": MAIN}
BUFFER_TESTS = "crates/larp-shader/src/emit/buffer_tests.rs"
ORIGINAL_BIAS = """                    let by = self.s.m.bin(c, Bin::SDiv, step, n);
                    *slot = self.s.m.bin(c, Bin::Add, *slot, by);"""
SAMPLE_CENTER = """                    let scaled = self.s.m.bin(c, Bin::Mul, *slot, n);
                    let biased = self.s.m.bin(c, Bin::Add, scaled, step);
                    let texel = self.unary(27, biased); // Round_ni (floor)
                    let half = self.s.m.f32(0.5f32.to_bits());
                    let center = self.s.m.bin(c, Bin::Add, texel, half);
                    *slot = self.s.m.bin(c, Bin::SDiv, center, n);"""


def replace_once(original, old, new):
    assert original.count(old) == 1, old
    return original.replace(old, new, 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("role", choices=REVISIONS)
    args = parser.parse_args()
    revision = REVISIONS[args.role]
    git = ["git", "-C", str(args.repo.resolve())]
    args.destination.mkdir()
    with subprocess.Popen([*git, "archive", revision], stdout=subprocess.PIPE) as source:
        with tarfile.open(fileobj=source.stdout, mode="r|") as tree:
            tree.extractall(args.destination, filter="data")
        assert source.wait() == 0
    tests = args.destination / BUFFER_TESTS
    if args.role == "parent":
        original = subprocess.check_output([*git, "show", f"{MERGED}:{BUFFER_TESTS}"], text=True)
        start = original.index("    /// In a program `by_hash::ROUNDED_POINT_SAMPLES`")
        end = original.index("\n    mod host_float_tests", start)
        original = original[:start] + original[end:]
        adapter = "fn apply_probe_override(_: bool) {}\n"
    else:
        original = tests.read_text()
        adapter = """
fn apply_probe_override(listed: bool) {
    use crate::emit::by_hash::{Lowering, set_test_lowering};
    set_test_lowering(Some(Lowering { rounded_points: listed, ..Lowering::default() }));
}
"""
    original = replace_once(original, "mod gpu {\n", "mod gpu {\n    mod point_probe;\n")
    original = replace_once(original, "        Texture { width: u32, levels: u16 },\n",
                            "        Texture { width: u32, levels: u16 },\n"
                            "        MipProbe { width: u32, levels: u16 },\n")
    original = replace_once(original, "                    TestView::Texture { width, levels } => {",
                            "                    TestView::Texture { width, levels }\n"
                            "                    | TestView::MipProbe { width, levels } => {")
    original = replace_once(original, "                                q.cast::<f32>().add(x as usize).write(x as f32);",
                            "                                let mark = if matches!(t.view, TestView::MipProbe { .. }) {\n"
                            "                                    1024 * u32::from(mip)\n"
                            "                                } else { 0 };\n"
                            "                                q.cast::<f32>().add(x as usize).write((x + mark) as f32);")
    tests.write_text(original)
    probe = tests.with_suffix("") / "gpu/point_probe.rs"
    probe.parent.mkdir(parents=True, exist_ok=True)
    probe.write_text(Path(__file__).with_name("point_probe.rs").read_text() + adapter)
    if args.role == "center":
        lower = tests.with_name("lower.rs")
        lower.write_text(replace_once(lower.read_text(), ORIGINAL_BIAS, SAMPLE_CENTER))


if __name__ == "__main__":
    main()
