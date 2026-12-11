#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Install the existing enabled arithmetic oracle into a disposable test archive."""

import argparse
from pathlib import Path


HERE = Path(__file__).resolve().parent
TESTS = Path("crates/larp-shader/src/emit/buffer_tests.rs")


def replace_once(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def install(archive):
    tests = archive / TESTS
    text = tests.read_text()
    assert "mod half_fma_reference" not in text
    assert "fn fused_half_multiply_add_rounds_once" not in text
    goracle = (HERE / "gpu.rs").read_text()
    goracle = replace_once(goracle, "    #[test]\n", "    #[test]\n    #[ignore = \"explicit shader-arms replay\"]\n")
    goracle = replace_once(goracle, "        let cases = [", "        let (host, output) = fp16_arm_device();\n        let cases = [")
    goracle = replace_once(goracle,
        """                    let shader = build_cs_with(&body, false, [1, 1, 1], wave64, false);
                    run_cases(&shader, &inputs, |backend, [a, b, c, expected], got| {""",
        """                    let shader = build_cs_with(&body, false, [1, 1, 1], wave64, true);
                    let stem = format!("{name}-{rounding:?}-guest{}", if wave64 { 64 } else { 32 });
                    std::fs::write(output.join(format!("{stem}.dxil")), &shader.dxil).unwrap();
                    let Some(host) = &host else { continue };
                    let results = run(host, &shader, &inputs, None).unwrap();
                    assert_eq!(results.len(), inputs.len());
                    let mut words = String::from("a\\tb\\tc\\texpected\\tobserved\\n");
                    for (&[a, b, c, expected], got) in inputs.iter().zip(results) {
                        let backend = "physical";""")
    goracle = replace_once(goracle, """                        );
                    });""", """                        );
                        use std::fmt::Write as _;
                        writeln!(words, "{a:08x}\\t{b:08x}\\t{c:08x}\\t{expected:08x}\\t{got:08x}").unwrap();
                    }
                    std::fs::write(output.join(format!("{stem}.tsv")), words).unwrap();""")
    additions = (HERE / "physical.rs").read_text() + "\n" + goracle
    patched = replace_once(text, "mod gpu {\n", "mod gpu {\n" + additions + "\n\n")
    tests.write_text(patched.rstrip() + "\n\n" + (HERE / "oracle.rs").read_text().strip() + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    install(parser.parse_args().archive)
