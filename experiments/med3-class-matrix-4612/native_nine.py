#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the nine enabled-test witness triples on both native wave widths."""

import argparse
from collections import defaultdict
import csv
import hashlib
from pathlib import Path
import re
import subprocess
import sys

from crosscheck import compare
from inputs import GUEST, HERE, rows

NATIVE = HERE / "native"
sys.path.insert(0, str(NATIVE if NATIVE.is_dir() else GUEST))
from hip_readback import driver


S = 0x7f812345
Q = 0x7fc00000
P = 0x7f800000
N = 0xff800000
M = 0x80000000
ONE = 0x3f800000
CASES = (
    ("snan-first-infinities", (S, N, P)),
    ("snan-middle-infinities", (N, S, P)),
    ("snan-last-infinities", (N, P, S)),
    ("snan-first-finite-signs", (S, 0xbf800000, ONE)),
    ("snan-first-negative-zero", (S, N, M)),
    ("snan-first-positive-zero", (S, N, 0)),
    ("no-snan-negative-zero", (P, M, N)),
    ("no-snan-positive-zero", (P, 0, N)),
    ("snan-before-qnan", (S, ONE, Q)),
)
EXPECTED = (
    (N, P), (N, P), (N, Q), (0xbf800000, ONE), (N, M), (N, 0),
    (M, M), (0, 0), (ONE, Q),
)


def build(args):
    args.build.mkdir(parents=True, exist_ok=True)
    with (args.build / "manifest.tsv").open("w", newline="") as stream:
        manifest = csv.writer(stream, delimiter="\t", lineterminator="\n")
        manifest.writerow(("wave", "ieee", "dx10", "denorm", "code_object", "sha256"))
        for wave in (32, 64):
            for ieee in (0, 1):
                name = f"w{wave}-i{ieee}-x0-d0-set{ieee}"
                original = (args.templates / f"{name}.s").read_text()
                # Start with denorm preservation, then clear FP_DENORM32 before
                # writing IEEE, in the same order as the translator fixture.
                source, count = re.subn(r"(\.amdhsa_float_denorm_mode_32\s+)0\b", r"\g<1>3", original)
                assert count == 1
                write = f"s_setreg_imm32_b32 hwreg(HW_REG_MODE, 9, 1), {ieee}"
                fp32 = "s_setreg_imm32_b32 hwreg(HW_REG_MODE, 4, 2), 0"
                assert source.count(write) == 1
                source = source.replace(write, f"{fp32}\n\ts_nop 7\n\t{write}")
                asm, obj, module = (args.build / f"{name}.{ext}" for ext in ("s", "o", "hsaco"))
                asm.write_text(source)
                flag = "-mwavefrontsize64" if wave == 64 else "-mno-wavefrontsize64"
                subprocess.run([args.clang, "--target=amdgcn-amd-amdhsa", "-mcpu=gfx1036", flag,
                                "-c", asm, "-o", obj], check=True)
                subprocess.run([args.lld, "-flavor", "gnu", "-shared", obj, "-o", module], check=True)
                dis = subprocess.check_output([args.objdump, "-d", "--mcpu=gfx1036", module.name],
                                              cwd=args.build, text=True)
                lines = [s.split("//")[0].strip() for s in dis.splitlines() if "//" in s]
                start = lines.index(fp32)
                assert lines[start + 1:start + 4] == ["s_nop 7", write, "s_nop 7"]
                assert lines[start + 4].startswith("v_med3_f32")
                (args.build / f"{name}.dis").write_text(dis)
                manifest.writerow((wave, ieee, 0, 0, module.name, hashlib.sha256(module.read_bytes()).hexdigest()))


def summarize(raw):
    observed = defaultdict(set)
    lanes = defaultdict(set)
    all_lanes = defaultdict(list)
    inputs = dict(CASES)
    for row in rows(raw):
        name = row["case"]
        ieee, wave, lane = (int(row[k]) for k in ("requested_ieee", "wave", "lane"))
        assert int(row["mode"], 16) == (0xc0 | (ieee << 9))
        all_lanes[wave, ieee].append(lane)
        if name.startswith("pad-"):
            assert int(row["med3"], 16) == ONE
            continue
        assert tuple(int(row[k], 16) for k in "abc") == inputs[name]
        observed[name, ieee].add(row["med3"])
        lanes[name, wave, ieee].add(lane)
    for wave in (32, 64):
        for ieee in (0, 1):
            assert all_lanes[wave, ieee] == [index % wave for index in range(64)]
            for pos, (name, _) in enumerate(CASES):
                assert lanes[name, wave, ieee] == {pos, (32 + pos) % wave}
    summary = []
    for (name, triple), (expected_off, expected_on) in zip(CASES, EXPECTED, strict=True):
        off, = observed[name, 0]
        on, = observed[name, 1]
        assert compare(int(off, 16), expected_off) == "matches", (name, off, expected_off)
        assert compare(int(on, 16), expected_on) == "matches", (name, on, expected_on)
        summary.append((name, *(f"{x:08x}" for x in triple), off, on))
    return summary


def record(out, summary):
    with out.open("w", newline="") as stream:
        table = csv.writer(stream, delimiter="\t", lineterminator="\n")
        table.writerow(("case", "a", "b", "c", "ieee0", "ieee1"))
        table.writerows(summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "run", "check"))
    parser.add_argument("--build", type=Path, default=HERE / "native-nine-build")
    parser.add_argument("--templates", type=Path, default=(NATIVE / "templates" if NATIVE.is_dir()
                                                          else GUEST / "build-explicit"))
    parser.add_argument("--output", type=Path, default=HERE / "results")
    parser.add_argument("--clang", default="clang++-21")
    parser.add_argument("--lld", default="lld")
    parser.add_argument("--objdump", default="llvm-objdump-21")
    args = parser.parse_args()
    if args.action == "build":
        build(args)
        return
    args.output.mkdir(parents=True, exist_ok=True)
    raw = args.output / "native-nine-raw.tsv"
    out = args.output / "native-nine.tsv"
    if args.action == "run":
        # The later copy establishes the wave width by its lane IDs. Padding
        # verifies every lane in the group, independent of the nine witnesses.
        samples = [(f"pad-{lane}", (ONE, ONE, ONE)) for lane in range(64)]
        samples[:len(CASES)] = CASES
        samples[32:32 + len(CASES)] = CASES
        driver(args.build, raw, 0, None, probe_cases=samples)
    summary = summarize(raw)
    if args.action == "run":
        record(out, summary)
    else:
        assert summary == [tuple(row.values()) for row in rows(out)]
    print("Both full wave lane patterns, fixed MODE bits, and all nine expectation classes verified.")


if __name__ == "__main__":
    main()
