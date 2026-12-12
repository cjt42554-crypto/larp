#!/usr/bin/env python3
"""Check the pinned XMA fixture refresh and stereo PCM rounding with local rustc."""

import argparse
import csv
from difflib import unified_diff
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
PINS = {
    "previous-2818": "1252390bd11706b438cdfa082de5df5ddd66d4a0",
    "current-2818": "3c34ea6766d01a0a26b62dc8885d373018df0b37",
    "buffered-4649": "f21a0d60205695cc03ee99715e7e8bba13082cec",
    "buffered-exact": "86471f994acbd0e5bdb2e668bf298663e8b0edc8",
}
PREVIOUS_2818 = "06e452d9de222c1e224c3f56ea218608aed0d3d6"
XMA = "crates/larp-formats/src/xma.rs"
TABLE = "crates/larp-formats/src/xma/tables.rs"
CONVOLUTION = "crates/larp-hle/src/modules/dsp/convolution.rs"
MARKER = "#[cfg(test)]\nmod tests {"
BUILDER = '    #[cfg(target_arch = "x86_64")]\n    fn synthetic_valid_frame('
TRAILER = '    #[cfg(target_arch = "x86_64")]\n    #[test]\n    fn synthetic_benchmark_frames_end_with_two_trailer_bits()'
NEXT_TEST = "\n    #[test]\n    fn avx2_window_overlap_and_pcm_match_scalar()"
HALVES_NAME = "refresh_stereo_exact_halves_across_tail"
FRAME_NAME = "refresh_frame_layout_and_decode"
DSP_NAME = "refresh_separate_dsp_fixture"
TRAILER_NAME = "synthetic_benchmark_frames_end_with_two_trailer_bits"
DISTRIBUTION_NAME = "refresh_random_input_distribution"
GIT_ENV = {**os.environ, "GIT_NO_LAZY_FETCH": "1"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def source(repo, pin, path):
    return subprocess.check_output(["git", "-C", str(repo), "show", f"{pin}:{path}"], env=GIT_ENV)


def between(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first + len(start))]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_tsv(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def augment(arm, text, head, dsp_frame, dsp_bits):
    current = arm == "current-2818"
    before = arm == "previous-2818"
    reference = current or before
    probe = (HERE / "refresh-probe.rs").read_text()
    probe = probe.replace("DSP_BYTES", ", ".join(map(str, dsp_frame))).replace("DSP_BITS", str(dsp_bits))
    probe = probe.replace("UPSTREAM_TRAILER", "8" if before else "2")
    probe = probe.replace("READER",
                          "Bits { data: &frame, pos: 0, end: bits }" if reference
                          else "Bits::new(&frame, 0, bits)")
    probe = probe.replace("APPEND_STEREO", "push_pcm_stereo" if reference else "append_i16_stereo")
    if before:
        # Run the new upstream check on the old helper as the trailer negative control.
        probe += "\n" + between(head, TRAILER, NEXT_TEST)
    if not reference:
        # Adapt only the synthetic fixture test to the actual buffered reader.
        probe += "\n" + between(head, BUILDER, TRAILER)
        probe += "\n" + between(head, TRAILER, NEXT_TEST).replace(
            "Bits { data: &frame, pos: 0, end: bits }", "Bits::new(&frame, 0, bits)",
        )
    if reference:
        shifts = re.findall(r"\(seed >> (\d+)\) as i32\) as f32\) / \(i32::MAX as f32\) \* (1\.25|0\.9)", text)
        shifts = {amplitude: shift for shift, amplitude in shifts}
        require(shifts == {"1.25": "32", "0.9": "32"} if current else
                shifts == {"1.25": "33", "0.9": "33"}, "unexpected source LCG formula")
        distribution = (HERE / "distribution-probe.rs").read_text()
        probe += distribution.replace("PARITY_SHIFT", shifts["1.25"]).replace("BENCH_SHIFT", shifts["0.9"])
    require(text.count(MARKER) == 1, "expected only one source test module")
    return text.replace(MARKER, MARKER + "\n" + probe, 1)


def run_test(binary, name, pass_expected, path):
    command = [str(binary), "--exact", f"xma::tests::{name}", "--test-threads=1", "--nocapture"]
    test = subprocess.run(command, capture_output=True, text=True, timeout=45)
    digest_line = (r"^test result: ok\. 1 passed; 0 failed;" if pass_expected
                   else r"^test result: FAILED\. 0 passed; 1 failed;")
    require((test.returncode == 0) == pass_expected and re.search(digest_line, test.stdout, re.M),
            f"unexpected outcome for {name}:\n{test.stdout[:3000]}\n{test.stderr}")
    if not pass_expected:
        require("assertion" in test.stderr and "left:" in test.stderr and "right:" in test.stderr,
                f"expected a value assertion failure in {name}")
    log = test.stdout + test.stderr
    path.write_text(log, encoding="utf-8")
    return log


def collect_arm(arm, production, table, current, dsp_frame, dsp_bits, compiler, out):
    text = production.decode()
    branch = out / arm
    branch.mkdir()
    cases = [
        (FRAME_NAME, True),
        (DSP_NAME, True),
        (TRAILER_NAME, arm != "previous-2818"),
        (HALVES_NAME, arm != "buffered-4649"),
    ]
    if arm.endswith("-2818"):
        cases.extend((
            (DISTRIBUTION_NAME, True),
            ("avx2_window_overlap_and_pcm_match_scalar", True),
            ("decoder_avx2_matches_scalar_end_to_end", True),
        ))
    else:
        cases.append(("avx2_overlap_and_pcm_match_scalar_peak_and_rms", True))
    logs = {}
    with tempfile.TemporaryDirectory(dir=out, prefix=f"build-{arm}-") as directory:
        work = Path(directory)
        (work / "xma").mkdir()
        (work / "lib.rs").write_text("#![allow(dead_code)]\nmod xma;\n")
        (work / "xma.rs").write_text(augment(arm, text, current, dsp_frame, dsp_bits))
        (work / "xma/tables.rs").write_bytes(table)
        binary = work / "xma-tests"
        subprocess.run([compiler, "--edition=2024", "--test", "-Copt-level=2",
                        "-Ctarget-cpu=x86-64", "-Cdebuginfo=0", "lib.rs", "-o", str(binary)],
                       cwd=work, env={**os.environ, "TMPDIR": str(work)}, check=True, timeout=90)
        for name, passing in cases:
            logs[name] = run_test(binary, name, passing, branch / f"{name}.txt")
    expect = ([(640, -640)] * 8 + [(641, -641)] if arm == "buffered-4649" else [(641, -641)] * 9)
    _, csr, words = next(line.split("\t") for line in logs[HALVES_NAME].splitlines() if line.startswith("PCM\t"))
    words = list(map(int, words.split(",")))
    require(len(words) == 18 and list(zip(words[::2], words[1::2])) == expect, f"unexpected 9-pair output for {arm}")
    require((int(csr) >> 13) & 3 == 0, "host did not use nearest rounding")
    values = {}
    for line in logs[FRAME_NAME].splitlines():
        if not line.startswith("FRAME\t"):
            continue
        (_, channels, trailer, bits, size, consumed, second_start, samples, negative, zero,
         positive, encoded, pcm, carry) = line.split("\t")
        channels, trailer = int(channels), int(trailer)
        expected_size = 1280 * channels
        require(int(samples) == expected_size, f"unexpected sample extent in {arm}")
        require(len(bytes.fromhex(pcm)) == 2 * expected_size and len(bytes.fromhex(carry)) == 1024 * channels,
                f"output payload size differs in {arm}")
        require(int(second_start) == 32 + int(bits), f"unexpected second frame offset in {arm}")
        values[channels, trailer] = (
            int(bits), int(size), int(consumed), int(second_start), int(samples),
            int(negative), int(zero), int(positive), bytes.fromhex(encoded), bytes.fromhex(pcm), bytes.fromhex(carry),
        )
    require(set(values) == {(1, 8), (1, 2), (2, 8), (2, 2)}, f"frame matrix missing cases in {arm}")
    dsp_row, = (line.split("\t")[1:] for line in logs[DSP_NAME].splitlines() if line.startswith("DSP\t"))
    dsp_numeric = tuple(map(int, dsp_row[:9]))
    old_bits, old_size, new_bits, new_size, consumed, samples, negative, zero, positive = dsp_numeric
    fixed = bytes.fromhex(dsp_row[9])
    require((old_bits, old_size, new_size) == (dsp_bits, len(dsp_frame), len(fixed))
            and new_bits == consumed + 2 and old_bits == consumed + 8
            and samples == 24 * 1024 and negative + zero + positive == samples,
            f"unexpected embedded DSP fixture receipt for {arm}")
    dsp_result = (*dsp_numeric, fixed, bytes.fromhex(dsp_row[10]), bytes.fromhex(dsp_row[11]))
    distribution = [
        (arm, *line.split("\t")[1:])
        for line in logs.get(DISTRIBUTION_NAME, "").splitlines() if line.startswith("SIGN\t")
    ]
    results = [(arm, name, "pass" if expect_pass else "expected-fail") for name, expect_pass in cases]
    print(f"{arm}: checked {len(cases)} focused tests", flush=True)
    half_steps = (arm, f"0x{int(csr):08x}", *words[0:2], *words[16:18],
                  sum(pair != (641, -641) for pair in expect))
    return values, half_steps, distribution, results, dsp_result


def validate_frames(all_frames):
    table = []
    for arm, frames in all_frames.items():
        for channels in (1, 2):
            old, new = frames[channels, 8], frames[channels, 2]
            require(old[0] == new[0] + 6 and old[2] == new[2], "declared/payload lengths differ incorrectly")
            old_binary, new_binary = ("".join(f"{byte:08b}" for byte in f[8]) for f in (old, new))
            require(old_binary[15:old[2]] == new_binary[15:new[2]], "coded payload differs")
            require(old[9:] == new[9:], f"old/new PCM or carry differs in {arm}")
        for (channels, trailer), record in frames.items():
            values = (arm, channels, trailer, *record[:8], *(sha(data) for data in record[8:]))
            table.append(values)
    current_frames = all_frames["current-2818"]
    for arm, frames in all_frames.items():
        require(frames == current_frames, f"fixture, PCM or carry differs for {arm}")
    return table


def dsp_patch(text, old, corrected, old_bits, corrected_bits):
    require(len(old) == len(corrected) and old[2:] == corrected[2:], "unexpected DSP payload difference")
    original = f"const XMA2_STEREO_FRAME: [u8; {len(old)}] = [\n            {old[0]}, {old[1]},"
    replacement = f"const XMA2_STEREO_FRAME: [u8; {len(old)}] = [\n            {corrected[0]}, {corrected[1]},"
    expect = (original, f"Valid {old_bits}-bit stereo XMA2 frame", f"const XMA2_FRAME_BITS: usize = {old_bits};")
    update = (replacement, f"Valid {corrected_bits}-bit stereo XMA2 frame",
              f"const XMA2_FRAME_BITS: usize = {corrected_bits};")
    patched = text
    for before, after in zip(expect, update):
        require(patched.count(before) == 1, "unexpected DSP fixture source anchor")
        patched = patched.replace(before, after, 1)
    return "".join(unified_diff(text.splitlines(keepends=True), patched.splitlines(keepends=True),
                                fromfile=f"a/{CONVOLUTION}", tofile=f"b/{CONVOLUTION}", n=2)).replace("\n \n", "\n\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("out", type=Path, help="new directory for the receipts")
    parser.add_argument("--rustc", default="rustc")
    args = parser.parse_args()
    home = Path(os.getenv("RUSTUP_HOME", ""))
    require(home.is_absolute() and home.is_dir() and os.getenv("RUSTUP_TOOLCHAIN") == "1.100.1",
            "use the installed Rust 1.100.1 with its absolute RUSTUP_HOME")
    compiler = subprocess.check_output([args.rustc, "--version"], text=True).strip()
    require(compiler.startswith("rustc 1.100.1 "), "unexpected compiler version")
    args.out.mkdir(parents=True)
    sources = {arm: source(args.repo, pin, XMA) for arm, pin in PINS.items()}
    tables = {arm: source(args.repo, pin, TABLE) for arm, pin in PINS.items()}
    require(sources["previous-2818"] == source(args.repo, PREVIOUS_2818, XMA), "older 2818 xma.rs differs")
    require(len({sha(table) for table in tables.values()}) == 1, "XMA tables differ")
    before, current = (sources[arm].decode() for arm in ("previous-2818", "current-2818"))
    require(before.split(MARKER)[0] == current.split(MARKER)[0], "production decoder changed")
    quantizer = "/// Converts 8 `f32` PCM"
    cfg = '#[cfg(target_arch = "x86_64")]\n#[target_feature(enable = "avx2")]\nunsafe fn '
    fix = sources["buffered-exact"].decode()
    require(between(current, quantizer, cfg + "push_pcm_mono_avx2")
            == between(fix, quantizer, cfg + "append_i16_mono_avx2"), "integration quantizer differs")
    convolution = source(args.repo, PINS["buffered-4649"], CONVOLUTION).decode()
    match = re.search(r"const XMA2_STEREO_FRAME: \[u8; 69\] = \[([^]]+)\];", convolution)
    dsp_frame = bytes(int(token) for token in re.findall(r"\d+", match[1]))
    dsp_bits = int(re.search(r"const XMA2_FRAME_BITS: usize = (\d+);", convolution)[1])
    frames, pcm, signs, tests, dsp = {}, [], [], [], {}
    for arm in PINS:
        records, half_steps, distribution, results, dsp[arm] = collect_arm(
            arm, sources[arm], tables[arm], current, dsp_frame, dsp_bits, args.rustc, args.out,
        )
        frames[arm] = records
        pcm.append(half_steps)
        signs.extend(distribution)
        tests.extend(results)
    frame_table = validate_frames(frames)
    normalized = dsp["current-2818"][9]
    require(all(row == dsp["current-2818"] for row in dsp.values()),
            "normalized DSP fixture, PCM or carry differs across readers")
    require(dsp_frame != frames["previous-2818"][2, 8][8], "DSP and benchmark fixtures unexpectedly match")
    (args.out / "dsp-fixture-trailer.patch").write_text(
        dsp_patch(convolution, dsp_frame, normalized, dsp_bits, dsp["current-2818"][2]), encoding="utf-8",
    )
    write_tsv(args.out / "frames.tsv",
              ("arm", "channels", "trailer_bits", "declared_bits", "bytes", "payload_consumed_bits",
               "next_frame_bit", "samples_after_flush", "negative", "zero", "positive",
               "fixture_sha256", "pcm_s16le_sha256", "carry_f32le_sha256"), frame_table)
    write_tsv(args.out / "pcm.tsv", ("arm", "mxcsr", "first_left", "first_right", "ninth_left",
                                      "ninth_right", "mismatching_pairs"), pcm)
    write_tsv(args.out / "sample-signs.tsv", ("arm", "stage", "draws", "negative", "zero", "positive",
                                               "min", "max"), signs)
    write_tsv(args.out / "tests.tsv", ("arm", "test", "outcome"), tests)
    write_tsv(args.out / "dsp-fixture.tsv",
              ("arm", "previous_bits", "previous_bytes", "normalized_bits", "normalized_bytes",
               "payload_consumed_bits", "samples", "negative", "zero", "positive", "fixture_sha256",
               "pcm_s16le_sha256", "carry_f32le_sha256"),
              ((arm, *record[:9], *(sha(data) for data in record[9:])) for arm, record in dsp.items()))
    receipt = {"compiler": compiler, "pins": PINS,
               "source_sha256": {label: sha(data) for label, data in sources.items()},
               "shared_tables_sha256": sha(tables["current-2818"]),
               "separate_buffered_dsp_fixture_sha256": sha(dsp_frame)}
    (args.out / "provenance.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
