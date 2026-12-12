#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Export the raw numeric output and selected metadata from a completed run."""

from argparse import ArgumentParser
from collections import Counter
import csv
from hashlib import sha256
from pathlib import Path
import re
from shutil import copyfile


ROOT = Path(__file__).resolve().parent.parent
CARDS = ("radeon", "nvidia")
ADDRESS_VARIANTS = ("imul", "insert", "recip", "plainbits", "narrow")
ADAPTER = re.compile(r"^adapter=([0-9a-f:]+) flags=(0x[0-9a-f]+) guest_wave=(\d+) available_waves=(\d+)\.\.=(\d+)$", re.MULTILINE)
READBACK = re.compile(r"^readback width=(\d+) height=(\d+) taps=(\d+) groups=(\d+) words_per_variant=(\d+) hash=([0-9a-f]{16})$", re.MULTILINE)
RAW_SHIFT = re.compile(r"^  (%\d+) = lshr i32 %\d+, 26\n  %\d+ = and i32 \1, (12|16)$", re.MULTILINE)
IMUL = re.compile(r"^  (%\d+) = call %dx.types.twoi32 @dx.op.binaryWithTwoOuts.i32\(i32 41,", re.MULTILINE)


def tsv(path, columns, rows):
    with path.open("w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def accepted(path):
    log = path.read_text(encoding="utf-8")
    assert "test result: ok. 1 passed; 0 failed;" in log, path.name
    return log


def dxv(path):
    assert "Validation succeeded." in path.read_text(encoding="utf-8"), path.name


def seal(path):
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        digest, filename = line.split(maxsplit=1)
        assert re.fullmatch(r"[0-9a-f]{64}", digest)
        assert filename not in result
        result[filename] = digest
    return result


def timing_program(capture, recorded, side, role, taps):
    arm = "signed" if side == "A" else "hybrid"
    program = capture / arm / f"tap{taps}.dxil"
    bindings = program.with_suffix(".bindings")
    for path in (program, bindings):
        relative = path.relative_to(capture).as_posix()
        assert file_hash(path) == recorded[relative], relative
    dxv(program.with_suffix(".dxv.log"))
    disassembly = program.with_suffix(".dxil.txt").read_text(encoding="utf-8")
    sample_calls = len(re.findall(r"^  .* call .*@dx.op.sampleLevel.f32\(", disassembly, re.MULTILINE))
    masks = RAW_SHIFT.findall(disassembly)
    assert sample_calls == taps and len(masks) == 1
    mul = IMUL.findall(disassembly)
    hi_fields = sum(any(line.startswith("  ") and f"extractvalue %dx.types.twoi32 {word}, 0" in line
                        for line in disassembly.splitlines()) for word in mul)
    assert hi_fields == len(mul)
    bfi = len(re.findall(r"call i32 @dx.op.quaternary.i32\(i32 53,", disassembly))
    ubfe = len(re.findall(r"call i32 @dx.op.tertiary.i32\(i32 52,", disassembly))
    return (side, role, taps, program.stat().st_size, file_hash(program), file_hash(bindings),
            sample_calls, len(mul), hi_fields, bfi, ubfe, masks[0][1], "passed")


def collect_timing(pairs, work, replacement, evidence):
    adapters, readbacks, programs, executables = [], [], [], []
    origins = []
    for pair in pairs:
        roles = pair.split("-")
        original = (replacement if "narrow" in roles else work) / pair
        if replacement == work:
            origin = "single-run"
        else:
            origin = "scoped-rerun" if "narrow" in roles else "initial"
        origins.append((pair, origin))
        dest = evidence / "timing" / pair
        dest.mkdir(parents=True)
        copyfile(original / "summary.tsv", dest / "summary.tsv")
        hashes = {Path(file).name: digest for file, digest in seal(original / "exe-hashes").items()}
        assert set(hashes) == {f"{name}.exe" for name in (*roles, "wide")}
        executables.extend((pair, role, hashes[f"{role}.exe"]) for role in (*roles, "wide"))
        for card in CARDS:
            capture = original / "capture" / card
            copyfile(capture / "pairs.tsv", dest / f"{card}.tsv")
            input_hashes = seal(capture / "hashes")
            assert len(input_hashes) == 8
            for side, role in zip(("A", "B"), roles, strict=True):
                for taps in (1, 4):
                    emitted = timing_program(capture, input_hashes, side, role, taps)
                    assert emitted[-2] == "12", (pair, card, side, taps, emitted[-2])
                    programs.append((pair, card, *emitted))
            for phase, repeats in (("check", 1), ("time", 2)):
                log = accepted(capture / f"{phase}.log")
                identity, = ADAPTER.findall(log)
                adapters.append((pair, card, phase, *identity))
                rows = READBACK.findall(log)
                assert len(rows) == 8 * repeats
                passes = Counter()
                for w, h, taps, groups, count, digest in rows:
                    shape = (w, h, taps, groups)
                    readbacks.append((pair, card, phase, passes[shape], *shape, count, digest))
                    passes[shape] += 1
                assert len(passes) == 8 and set(passes.values()) == {repeats}
    tsv(evidence / "timing-adapters.tsv", ("pair", "adapter", "phase", "pci_id", "flags", "guest_wave",
                                          "available_wave_min", "available_wave_max"), adapters)
    tsv(evidence / "timing-readbacks.tsv", ("pair", "adapter", "phase", "pass", "width", "height", "taps", "groups",
                                           "words_per_variant", "hash"), readbacks)
    tsv(evidence / "timing-containers.tsv", ("pair", "adapter", "side", "variant", "taps", "bytes", "dxil_sha256",
                                            "bindings_sha256", "sample_calls", "imul_calls", "high_extracts", "bfi_calls",
                                            "ubfe_calls", "packed_raw_store_mask", "dxv"), programs)
    tsv(evidence / "timing-executables.tsv", ("pair", "role", "recorded_sha256"), executables)
    tsv(evidence / "timing-origins.tsv", ("pair", "campaign"), origins)


def collect_address(work, replacement, evidence):
    programs = []
    for variant in ADDRESS_VARIANTS:
        for card in CARDS:
            capture = (replacement if variant == "narrow" else work) / f"signed-{variant}" / "capture" / card
            dest = evidence / "address" / variant / card
            dest.mkdir(parents=True)
            for arm, name in (("signed", "signed"), ("hybrid", variant)):
                source = capture / f"address-{arm}"
                accepted(source / "check.log")
                copyfile(source / "signed.tsv", dest / f"{name}.tsv")
            candidate = capture / "address-hybrid"
            shaders = sorted(candidate.glob("*.dxil"))
            assert len(shaders) == 60
            for shader in shaders:
                dxv(shader.with_suffix(".dxil.dxv.log"))
                programs.append((variant, card, shader.stem, shader.stat().st_size, file_hash(shader), "passed"))
    tsv(evidence / "address-containers.tsv", ("variant", "adapter", "fixture", "bytes", "dxil_sha256", "dxv"), programs)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("wide", type=Path, help="root of the wide timing captures")
    parser.add_argument("matches", type=Path, help="root of the physical signed-address captures")
    parser.add_argument("evidence", type=Path, help="directory to receive timing and address data")
    parser.add_argument("--narrow-wide", type=Path, help="separate timing capture root for the scoped narrow runs")
    parser.add_argument("--narrow-address", type=Path, help="separate address capture root for the scoped narrow run")
    args = parser.parse_args()
    pairs = (ROOT / "pairs.txt").read_text().split()
    assert len(pairs) == len(set(pairs)) == 14
    assert not any((args.evidence / name).exists() for name in ("timing", "address"))
    args.evidence.mkdir(parents=True, exist_ok=True)
    collect_timing(pairs, args.wide, args.narrow_wide or args.wide, args.evidence)
    collect_address(args.matches, args.narrow_address or args.matches, args.evidence)
    print("Exported 28 timing tables, 20 address tables and the captured validation metadata")


if __name__ == "__main__":
    main()
