#!/usr/bin/env python3
"""Run the stereo PCM boundary test against three pinned local source trees."""

import argparse
from difflib import unified_diff
import io
import os
from pathlib import Path
import platform
import re
import subprocess
import tarfile
import tempfile


REVISIONS = {
    "4649-head": "f21a0d60205695cc03ee99715e7e8bba13082cec",
    "4649-fixed": "86471f994acbd0e5bdb2e668bf298663e8b0edc8",
    "2818-head": "06e452d9de222c1e224c3f56ea218608aed0d3d6",
}
SOURCE = "crates/larp-formats/src/xma.rs"
TABLES = "crates/larp-formats/src/xma"
REGRESSION_NAME = "xma::tests::stereo_pcm_rounds_ties_across_the_vector_tail"
BOUNDARY = """    #[test]
    fn stereo_pcm_rounds_ties_across_the_vector_tail() {
        let midpoint = f32::from_bits(0x3ca0_2000); // 640.5 in PCM units.
        let left = [midpoint; 17];
        let right = [-midpoint; 17];
        for pairs in [9, 7, 8, 10, 15, 16, 17] {
            let mut out = Vec::new();
            APPEND(&left[..pairs], &right[..pairs], &mut out);
            assert_eq!(out, [641_i16, -641].repeat(pairs), "stereo pair count {pairs}");
        }
    }

"""
DIAGNOSTIC = """\n#[cfg(test)]
mod pcm_nine_review {
    use super::*;

    #[test]
    fn report_stereo_pairs() {
        assert!(std::arch::is_x86_feature_detected!("avx2"));
        let mut csr = 0_u32;
        // SAFETY: the instruction writes four bytes into the live `csr` value.
        unsafe { std::arch::asm!("stmxcsr [{p}]", p = in(reg) &mut csr, options(nostack, preserves_flags)); }
        assert_eq!((csr >> 13) & 3, 0, "round-to-nearest-even MXCSR required");
        let midpoint = std::hint::black_box(f32::from_bits(0x3ca0_2000));
        assert_eq!(midpoint * 32768.0, 640.5);
        assert_eq!(midpoint.to_bits(), 0x3ca0_2000);
        assert_eq!((-midpoint).to_bits(), 0xbca0_2000);
        let left = [midpoint; 17];
        let right = [-midpoint; 17];
        println!();
        for pairs in [7, 8, 9, 10, 15, 16, 17] {
            let left = &left[..pairs];
            let right = &right[..pairs];
            let mut scalar = Vec::new();
            SCALAR
            assert_eq!(scalar, [641_i16, -641].repeat(pairs));
            let mut auto = Vec::new();
            APPEND(left, right, &mut auto);
            let mut vector = Vec::with_capacity(2 * pairs);
            // SAFETY: AVX2 was detected and `vector` has room for both lanes per pair.
            unsafe { VECTOR(left, right, &mut vector) };
            assert_eq!(auto, vector);
            let differences = auto.chunks_exact(2).zip(scalar.chunks_exact(2))
                .filter(|(got, expected)| got != expected).count();
            println!("PCM\\t{pairs}\\t{}\\t{}\\t{}\\t{}\\t{}\\t{}\\t{}\\t{differences}",
                pairs / 8 * 8, pairs % 8, auto[0], auto[1], auto[2 * pairs - 2], auto[2 * pairs - 1],
                format_args!("{},{}", scalar[0], scalar[1]));
        }
    }
}
"""
BUFFERED_ANCHOR = "    /// Verifies AVX2 `window_overlap` and PCM `i16` conversion parity against\n"
OVERLAP_ANCHOR = "    #[test]\n    fn avx2_window_overlap_and_pcm_match_scalar() {\n"
EXPECTED_HEADER = (
    "arm\tpairs\tvector_pairs\ttail_pairs\tfirst_left\tfirst_right\tlast_left\tlast_right"
    "\tscalar_pair\tmismatching_pairs\n"
)


def checked_test(binary, name, success=True):
    run = subprocess.run([str(binary), "--exact", name, "--nocapture", "--test-threads=1"],
                         capture_output=True, text=True, check=False)
    log = run.stdout + run.stderr
    done = "test result: ok. 1 passed; 0 failed" if success else "test result: FAILED. 0 passed; 1 failed"
    if (run.returncode == 0) != success or done not in log:
        raise ValueError(f"unexpected result for {name}\n{log}")
    return log


def overlay(code, overlap):
    append = "push_pcm_stereo" if overlap else "append_i16_stereo"
    anchor = OVERLAP_ANCHOR if overlap else BUFFERED_ANCHOR
    if code.count(anchor) != 1:
        raise ValueError("expected one insertion point in the existing XMA test module")
    regression = code.replace(anchor, BOUNDARY.replace("APPEND", append) + anchor)
    scalar = "append_i16_stereo_scalar(left, right, &mut scalar);"
    if overlap:
        scalar = ("let original = FORCE_SCALAR_AVX2.with(|flag| flag.replace(true));\n"
                  "            push_pcm_stereo(left, right, &mut scalar);\n"
                  "            FORCE_SCALAR_AVX2.with(|flag| flag.set(original));")
    diagnostic = DIAGNOSTIC.replace("SCALAR", scalar).replace("APPEND", append).replace("VECTOR", append + "_avx2")
    return regression, diagnostic


def validate_matrix(output, arm):
    seen = {}
    for line in output.splitlines():
        if not line.startswith("PCM\t"):
            continue
        _, pairs, vector, tail, fl, fr, ll, lr, scalar, unequal = line.split("\t")
        n, vector_pairs, tail_pairs, differences = map(int, (pairs, vector, tail, unequal))
        if n in seen:
            raise ValueError(f"duplicate length {n}")
        if (vector_pairs, tail_pairs) != (n // 8 * 8, n % 8):
            raise ValueError(f"incorrect extent for {n} pairs")
        old = arm == "4649-head"
        want_first = (640, -640) if old and vector_pairs else (641, -641)
        want_last = (640, -640) if old and vector_pairs and not tail_pairs else (641, -641)
        if (int(fl), int(fr)) != want_first or (int(ll), int(lr)) != want_last or scalar != "641,-641":
            raise ValueError(f"unexpected PCM for {arm}, {n} pairs: {line}")
        if differences != (vector_pairs if old else 0):
            raise ValueError(f"unexpected pair mismatch count: {line}")
        seen[n] = line.removeprefix("PCM\t")
    if set(seen) != {7, 8, 9, 10, 15, 16, 17}:
        raise ValueError("incomplete length coverage")
    return [f"{arm}\t{row}\n" for row in seen.values()]


def build_and_check(args, compiler, arm, revision):
    archive = subprocess.check_output([
        "git", "-C", str(args.repo), "archive", revision, SOURCE, TABLES,
    ])
    with tempfile.TemporaryDirectory(dir=args.out, prefix=f".{arm}-") as work:
        root = Path(work)
        with tarfile.open(fileobj=io.BytesIO(archive)) as contents:
            contents.extractall(root, filter="data")
        source = root / SOURCE
        code = source.read_text()
        overlap = arm == "2818-head"
        regression, diagnostic = overlay(code, overlap)
        source.write_bytes((regression + diagnostic).encode())
        patch_name = {
            "4649-head": "stereo-tail-head.patch",
            "4649-fixed": "stereo-tail-test.patch",
            "2818-head": "stereo-tail-2818.patch",
        }[arm]
        patch = "".join(unified_diff(
            code.splitlines(keepends=True), regression.splitlines(keepends=True),
            fromfile=f"a/{SOURCE}", tofile=f"b/{SOURCE}", n=3,
        )).replace("\n \n", "\n\n")
        (args.out / patch_name).write_text(patch)
        expected = Path(__file__).resolve().parent / "evidence" / patch_name
        if expected.read_text() != patch:
            raise ValueError(f"test-only patch mismatch for {arm}")

        lib = source.parent / "lib.rs"
        lib.write_text("#![allow(dead_code)]\nmod xma;\n")
        binary = root / "xma-tests"
        env = os.environ | {"TMPDIR": str(root), "RUST_BACKTRACE": "0"}
        subprocess.run([str(compiler), "--edition=2024", "--test", "-O", "-C", "target-cpu=x86-64",
                        "lib.rs", "-o", str(binary)], cwd=lib.parent, env=env, check=True)
        report = checked_test(binary, "xma::pcm_nine_review::report_stereo_pairs")
        old_head = arm == "4649-head"
        control = checked_test(binary, REGRESSION_NAME, success=not old_head)
        if old_head and "stereo pair count 9" not in control:
            raise ValueError("regression did not fail on the exact nine-pair witness")
        tests = []
        if overlap:
            tests.append("avx2_window_overlap_and_pcm_match_scalar")
        else:
            tests.append("avx2_overlap_and_pcm_match_scalar_peak_and_rms")
        if arm == "4649-fixed":
            tests.append("decoded_stereo_pcm_matches_scalar_on_the_complete_frame")
        combined = report + control + "".join(checked_test(binary, f"xma::tests::{test}") for test in tests)
        clean_log = "\n".join(line.rstrip() for line in combined.splitlines()) + "\n"
        clean_log = re.sub(r"(?<=') \(\d+\) panicked", " panicked", clean_log)
        (args.out / f"{arm}.txt").write_text(clean_log.rstrip() + "\n")
        return validate_matrix(report, arm)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=lambda name: Path(name).resolve())
    parser.add_argument("out", type=lambda name: Path(name).resolve())
    args = parser.parse_args()
    home = Path(os.getenv("RUSTUP_HOME", ""))
    if not home.is_absolute():
        parser.error("set RUSTUP_HOME to the absolute directory of the installed Rust 1.100.1 toolchain")
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("the review runner is for Linux x86-64 with AVX2")
    compiler = home / "toolchains/1.100.1-x86_64-unknown-linux-gnu/bin/rustc"
    version = subprocess.check_output([str(compiler), "--version"], text=True)
    args.out.mkdir(parents=True, exist_ok=True)
    matrix = [EXPECTED_HEADER]
    for arm, revision in REVISIONS.items():
        matrix.extend(build_and_check(args, compiler, arm, revision))
        print(f"{arm} {revision} validated", flush=True)
    (args.out / "pcm.tsv").write_text("".join(matrix))
    (args.out / "compiler.txt").write_text(version)


if __name__ == "__main__":
    main()
