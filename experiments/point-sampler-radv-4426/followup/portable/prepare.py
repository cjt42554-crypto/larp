#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare a pinned Larp snapshot with standalone synthetic readback tests."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import tarfile


MAIN = "e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad"
BUFFER_TESTS = Path("crates/larp-shader/src/emit/buffer_tests.rs")
FIXTURES = Path(__file__).resolve().parent
ADAPTER = """
fn apply_probe_override(listed: bool) {
    use crate::emit::by_hash::{Lowering, set_test_lowering};
    set_test_lowering(Some(Lowering { rounded_points: listed, ..Lowering::default() }));
}

fn apply_probe_host(_: bool) {}

mod signed;
"""


def replace_once(text, before, after):
    assert text.count(before) == 1, before
    return text.replace(before, after)


def install_tests(source):
    tests = source / BUFFER_TESTS
    text = replace_once(tests.read_text(), "mod gpu {\n", "mod gpu {\n    mod point_probe;\n")
    text = replace_once(
        text,
        "        Texture { width: u32, levels: u16 },\n",
        "        Texture { width: u32, levels: u16 },\n"
        "        MipProbe { width: u32, levels: u16 },\n"
        "        SignedProbe { width: u32, levels: u16 },\n",
    )
    text = replace_once(
        text,
        "                    TestView::Texture { width, levels } => {",
        "                    TestView::Texture { width, levels }\n"
        "                    | TestView::MipProbe { width, levels }\n"
        "                    | TestView::SignedProbe { width, levels } => {",
    )
    text = replace_once(
        text,
        "                                q.cast::<f32>().add(x as usize).write(x as f32);",
        """                                let mark = match t.view {
                                    TestView::MipProbe { .. } => 1024 * u32::from(mip),
                                    TestView::SignedProbe { .. } => 65536,
                                    _ => 0,
                                };
                                q.cast::<f32>().add(x as usize).write((x + mark) as f32);""",
    )
    tests.write_text(text)
    probe = tests.with_suffix("") / "gpu/point_probe.rs"
    probe.parent.mkdir(parents=True, exist_ok=True)
    probe.write_text((FIXTURES / "point_probe.rs").read_text() + ADAPTER)
    signed = probe.with_suffix("") / "signed.rs"
    signed.parent.mkdir()
    signed.write_bytes((FIXTURES / "point_signed.rs").read_bytes())


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("role", choices=("main", "corrected"))
    args = parser.parse_args()

    args.destination.mkdir()
    git = ["git", "-C", str(args.repo.resolve())]
    with subprocess.Popen([*git, "archive", MAIN], stdout=subprocess.PIPE) as source:
        with tarfile.open(fileobj=source.stdout, mode="r|") as archive:
            archive.extractall(args.destination, filter="data")
        assert source.wait() == 0
    if args.role == "corrected":
        subprocess.run(
            ["git", "apply", "--unidiff-zero", str(FIXTURES / "portable-coordinate.patch")],
            check=True,
            cwd=args.destination,
        )
    install_tests(args.destination)


if __name__ == "__main__":
    main()
