#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate the measured source overlays and synthetic guest programs."""

from argparse import ArgumentParser
import csv
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import tarfile


ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
BASE = "482e8b0c5bed5f2e41fd5c0429158e9e852e144e"
PREDECESSOR = "1dc42e523717596690a1a5430f0733b062cddb97"
FOLLOWUP = "experiments/point-sampler-radv-4426/followup/timing"
EMIT = Path("crates/larp-shader/src/emit")
LOWER = EMIT / "lower.rs"
TESTS = EMIT / "buffer_tests.rs"
GPU = EMIT / "buffer_tests/gpu"
VARIANTS = ("biased", "signed", "high", "narrow", "imul", "insert", "recip", "plainbits", "wide", "reuse16")
HELPER = "    fn rounded_point_coordinate("
END_HELPER = "    /// The high dword"
OLD_COORDINATE = """                let d = self.s.op(c, "getDimensions", Attr::ReadOnly, dims, 72, &[h, mip]);
                let step = self.s.m.f32((1.0f32 / 512.0).to_bits());
                for (k, slot) in cs.iter_mut().enumerate().take(spatial) {
                    let n = self.s.m.extract(c, d, k as u32);
                    let n = self.s.m.cast(c, Cast::UiToFp, n, f32t);
                    let by = self.s.m.bin(c, Bin::SDiv, step, n);
                    *slot = self.s.m.bin(c, Bin::Add, *slot, by);
                }"""
CELL_COORDINATE = """                let d = self.s.op(c, "getDimensions", Attr::ReadOnly, dims, 72, &[h, mip]);
                for (k, slot) in cs.iter_mut().enumerate().take(spatial) {
                    let n = self.s.m.extract(c, d, k as u32);
                    *slot = self.rounded_point_coordinate(*slot, n);
                }"""
GATE_DESCRIPTION = """            // For the programs `by_hash::ROUNDED_POINT_SAMPLES` names, choose the n.8 cell
            // from the raw coordinate before passing that cell's center to the host sampler.
            // Getting between adjacent host boundaries avoids quantizing this coordinate twice.
            // The host still applies its sampler addressing mode, offset and named level.
            // The grid of the console's own part is not measured. Unnormalised coordinates,
            // implicit levels, cubes, gathers, linear mip filters and non-immediate samplers
            // retain the standard translation.
"""
IMUL = """        let two = self.s.m.named_struct("dx.types.twoi32", vec![i32t, i32t]);
        let product = self.s.op(c, "binaryWithTwoOuts.i32", Attr::ReadNone, two, 41, &[factor, n]);
        let scaled = self.s.m.extract(c, product, 0);"""
PACK = '        let packed = self.s.op(c, "quaternary.i32", Attr::ReadNone, i32t, 53, &[k23, k7, bits, hidden]);'
EXTRACT = '        let exp = self.s.op(c, "tertiary.i32", Attr::ReadNone, i32t, 52, &[k8, k23, bits]);'
BIAS = "        let bias = self.s.m.bin(c, Bin::SDiv, step, size);"
RECIPROCAL = """        let unity = self.s.m.f32(1.0f32.to_bits());
        let inv = self.s.m.bin(c, Bin::SDiv, unity, size);
        let bias = self.s.m.bin(c, Bin::Mul, step, inv);"""
CENTER_DIV = "let center = self.s.m.bin(c, Bin::SDiv, center, size);"
CENTER_MUL = "let center = self.s.m.bin(c, Bin::Mul, center, inv);"


def replace_once(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def block(text, first, after, substitution):
    start = text.index(first)
    end = text.index(after, start)
    return text[:start] + substitution + text[end:]


def signed_lower(text):
    text = block(text, "            // For the programs `by_hash::ROUNDED_POINT_SAMPLES`", "            if op == 62", GATE_DESCRIPTION)
    text = replace_once(text, OLD_COORDINATE, CELL_COORDINATE)
    anchor = "    /// The high dword of a 32 × 32-bit product."
    text = replace_once(text, anchor, (FIXTURES / "lower-helper.rs").read_text() + anchor)
    return replace_once(text, "let (i32t, f32t) = (self.s.t.i32, self.s.t.f32);\n                let dims",
                        "let i32t = self.s.t.i32;\n                let dims")


def high_helper(helper):
    return block(helper, "        // floor(M * n / 2^11)", "        let k23 =", """        // A 24-bit signed significand fits after scaling by 2^7 and an
        // axis of at most 16384 after scaling by 2^14. Taking the high
        // signed product gives floor(M*n / 2^11), including negative inputs.
        let k7 = self.s.m.i32(7);
        let k14 = self.s.m.i32(14);
        let factor = self.s.m.bin(c, Bin::Shl, mantissa, k7);
        let n = self.s.m.bin(c, Bin::Shl, dimension, k14);
        let scaled = self.mul_hi(factor, n, true);
""")


def retarget_helper(helper):
    return replace_once(replace_once(helper, BIAS, RECIPROCAL), CENTER_DIV, CENTER_MUL)


def reused_helper(helper):
    residual = (FIXTURES / "residual.rs").read_text()
    residual = block(residual, "        let q =", "        let k =", "        let a = self.fmad(coord, size, step);\n")
    residual = replace_once(residual, "let k20 = self.s.m.i32(20);", "let k20 = self.s.m.i32(16);")
    residual = replace_once(residual, "let k12 = self.s.m.i32(12);", "let k12 = self.s.m.i32(16);")
    helper = block(helper, "        let hidden_bit =", "        " + CENTER_DIV, residual)
    return retarget_helper(helper)


def imul_helper(high, role):
    if role == "imul":
        return replace_once(high, "        let scaled = self.mul_hi(factor, n, true);", IMUL)
    start = """        let k7 = self.s.m.i32(7);
        let k8 = self.s.m.i32(8);
        let k14 = self.s.m.i32(14);
        let k23 = self.s.m.i32(23);
        let k31 = self.s.m.i32(31);
        let hidden = self.s.m.i32(0x4000_0000);
"""
    packed = PACK
    exponent = EXTRACT
    if role == "plainbits":
        start = replace_once(start, "        let k8 = self.s.m.i32(8);\n", "")
        packed = """        let mask = self.s.m.i32(0x3fff_ff80);
        let packed = self.s.m.bin(c, Bin::Shl, bits, k7);
        let packed = self.s.m.bin(c, Bin::And, packed, mask);
        let packed = self.s.m.bin(c, Bin::Or, packed, hidden);"""
        exponent = "        let exp = self.s.m.bin(c, Bin::LShr, abs, k23);"
    operands = """
        let sign = self.s.m.bin(c, Bin::AShr, bits, k31);
        let factor = self.s.m.bin(c, Bin::Xor, packed, sign);
        let factor = self.s.m.bin(c, Bin::Sub, factor, sign);
        let n = self.s.m.bin(c, Bin::Shl, dimension, k14);
"""
    helper = block(high, "        let hidden_bit =", "        let k130 =", start + packed + operands + IMUL + "\n" + exponent + "\n")
    return retarget_helper(helper) if role in ("recip", "plainbits") else helper


def historical_reuse16_extras(text):
    # The original whole-file replacements also changed these two functions.
    packed = "        let k26 = self.s.m.i32(26);\n        let k12 = self.s.m.i32(12);"
    exponent = "        let k20 = self.s.m.i32(20);\n        let k7ff = self.s.m.i32(0x7FF);"
    text = replace_once(text, packed, packed.replace("i32(12)", "i32(16)"))
    return replace_once(text, exponent, exponent.replace("i32(20)", "i32(16)"))


def lower_variants(baseline):
    signed = signed_lower(baseline)
    start = signed.index(HELPER)
    stop = signed.index(END_HELPER, start)
    helper = signed[start:stop]
    high = high_helper(helper)
    helpers = {"high": high, "narrow": reused_helper(helper), **{
        role: imul_helper(high, role) for role in ("imul", "insert", "recip", "plainbits")
    }}
    variants = {"biased": baseline, "signed": signed, "wide": signed,
                **{role: signed[:start] + body + signed[stop:] for role, body in helpers.items()}}
    variants["reuse16"] = historical_reuse16_extras(variants["narrow"])
    return variants


def test_module(baseline):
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
    for old, new in edits:
        baseline = replace_once(baseline, old, new)
    return baseline


def read_table(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def hash_bytes(raw):
    return sha256(raw).hexdigest()


def source_recipes(repo):
    git = ["git", "-C", str(repo)]
    show = lambda revision: subprocess.check_output([*git, "show", revision])
    pristine_lower = show(f"{BASE}:{LOWER.as_posix()}").decode()
    pristine_tests = show(f"{BASE}:{TESTS.as_posix()}").decode()
    prior_helper = show(f"{PREDECESSOR}:{FOLLOWUP}/lower-helper.rs")
    prior_timing = show(f"{PREDECESSOR}:{FOLLOWUP}/mip_timing.rs").decode()
    timing = (FIXTURES / "mip_timing.rs").read_text()
    assert prior_helper == (FIXTURES / "lower-helper.rs").read_bytes()
    assert prior_timing.replace("biased", "signed").replace("center", "hybrid").rstrip("\n") == timing.rstrip("\n")
    files = {f"{role}/lower.rs": text.encode() for role, text in lower_variants(pristine_lower).items()}
    files.update({
        "fixtures/buffer_tests.rs": test_module(pristine_tests).encode(),
        "fixtures/address.rs": (FIXTURES / "mip_hybrid_check.rs").read_bytes(),
        "fixtures/timing-emitter.rs": timing.encode(),
        "fixtures/timing-wide.rs": replace_once(timing, "[4096, 256]", "[4096, 16384]").encode(),
    })
    recorded = {row["input"]: row["sha256"] for row in read_table(ROOT / "evidence/source-inputs.tsv")}
    assert set(recorded) == set(files)
    for name, raw in files.items():
        assert hash_bytes(raw) == recorded[name], f"source mismatch for {name}: {hash_bytes(raw)}"
    return files


def decode_listing(text):
    fields = re.findall(r"encoding: \[([^\]]+)\]", text)
    assert fields
    return bytes(int(field, 16) for row in fields for field in row.split(","))


def check_guest():
    records = read_table(ROOT / "evidence/guest-inputs.tsv")
    assert len(records) == 4
    assert {(int(row["taps"]), int(row["wave"])) for row in records} == {(1, 32), (1, 64), (4, 32), (4, 64)}
    for row in records:
        stem = FIXTURES / "guest" / f"tap{row['taps']}-wave{row['wave']}"
        listing = stem.with_suffix(".encoding.txt").read_text()
        assert listing.count("image_sample_l ") == int(row["taps"])
        assert hash_bytes(stem.with_suffix(".s").read_bytes()) == row["assembly_sha256"]
        assert hash_bytes(decode_listing(listing)) == row["guest_sha256"]
    return records


def assemble(output, clang, records):
    output.mkdir()
    for row in records:
        taps, wave = row["taps"], row["wave"]
        stem = FIXTURES / "guest" / f"tap{taps}-wave{wave}"
        if clang:
            listing = subprocess.check_output([
                clang, "-cc1as", "-triple", "amdgcn-amd-amdhsa", "-target-cpu", "gfx1036",
                "-target-feature", f"+wavefrontsize{wave}", "-show-encoding", "-filetype", "asm",
                str(stem.with_suffix(".s")), "-o", "-",
            ], text=True)
        else:
            listing = stem.with_suffix(".encoding.txt").read_text()
        raw = decode_listing(listing)
        assert hash_bytes(raw) == row["guest_sha256"], stem.name
        (output / f"{stem.name}.gcn").write_bytes(raw)


def prepare(repo, output, files, guest, clang):
    output.mkdir(parents=True)
    source = output / "source"
    source.mkdir()
    git = ["git", "-C", str(repo), "archive", "--format=tar", BASE]
    with subprocess.Popen(git, stdout=subprocess.PIPE) as archive:
        with tarfile.open(fileobj=archive.stdout, mode="r|") as tree:
            tree.extractall(source, filter="data")
        assert archive.wait() == 0
    (source / TESTS).write_bytes(files["fixtures/buffer_tests.rs"])
    (source / GPU).mkdir(parents=True, exist_ok=True)
    (source / GPU / "mip_hybrid_check.rs").write_bytes(files["fixtures/address.rs"])
    (source / GPU / "mip_timing.rs").write_bytes(files["fixtures/timing-emitter.rs"])
    for role in VARIANTS:
        dest = output / "overlays" / role
        dest.mkdir(parents=True)
        (dest / "lower.rs").write_bytes(files[f"{role}/lower.rs"])
        timing = "fixtures/timing-wide.rs" if role == "wide" else "fixtures/timing-emitter.rs"
        (dest / "mip_timing.rs").write_bytes(files[timing])
    assemble(output / "guest", clang, guest)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="local Git repository containing both pinned commits")
    parser.add_argument("--output", type=Path, help="new working directory for the exported test source")
    parser.add_argument("--clang", help="reassemble from source with this LLVM clang instead of decoding the recorded listing")
    args = parser.parse_args()
    assert args.output or not args.clang, "--clang requires --output"
    files = source_recipes(args.repo)
    guest = check_guest()
    print(f"{len(files)} source inputs and {len(guest)} guest programs match the recorded hashes")
    if args.output:
        prepare(args.repo, args.output, files, guest, args.clang)


if __name__ == "__main__":
    main()
