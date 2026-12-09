#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Independently check GPU readbacks, DXIL metadata and optional RADV traces."""

import argparse
import csv
import hashlib
from pathlib import Path
import re
import struct
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
CASES_SHA256 = "04c40e127216d1c89c7ea36219ad20c49c5c4b371dbe3927ba95126111768638"
OPS = ("v_fma_f16", "v_fmac_f16", "v_pk_fma_f16")
MODES = ("rne", "rtz")
LANES = 64
SENTINEL = 0x5a3ca5c3


def sha(data):
    return hashlib.sha256(data).hexdigest()


def parse_cases():
    data = (HERE / "fma-cases.txt").read_bytes()
    assert sha(data) == CASES_SHA256
    cases = [tuple(int(word, 16) for word in line.split())
             for line in data.decode("ascii").splitlines() if line and not line.startswith("#")]
    assert len(cases) == len({c[:3] for c in cases}) == 3305
    return cases


def check_softfloat(cases, checker):
    inputs = b"".join(struct.pack("<3H", *case[:3]) for case in cases)
    output = subprocess.run([checker], input=inputs, capture_output=True, check=True).stdout
    assert len(output) == len(cases) * 4
    for case, row in zip(cases, struct.iter_unpack("<2H", output), strict=True):
        for expected, actual in zip(case[3:], row, strict=True):
            both_nan = 0x7c00 < (expected & 0x7fff) and 0x7c00 < (actual & 0x7fff)
            assert expected == actual or both_nan, (case, row)
    print(f"Verified {len(cases) * 2} expected results against Berkeley SoftFloat f16_mulAdd.")


def checked_dxil(path, args, temp):
    signed = temp / "checked.dxil"
    cmd = [args.dxv, f"-o={signed}", path]
    process = subprocess.run(cmd, check=True, capture_output=True, text=True)
    assert "Validation succeeded" in process.stdout + process.stderr, path
    raw = path.read_bytes()
    assert raw == signed.read_bytes(), f"validator changed GPU container {path}"
    assembly = subprocess.check_output([args.dxc, "-dumpbin", path], text=True)
    assert re.search(r"^;\s+WaveSize=64$", assembly, re.M), path
    assert re.search(r"^;\s+NumThreads=\(64,1,1\)$", assembly, re.M), path
    assert re.search(r"= call i32 @dx\.op\.waveGetLaneIndex\(", assembly), path
    return sha(raw)


def check_readback(raw, cases, packed, mode):
    assert len(raw) == LANES * 4 * len(cases)
    wrong = [set(), set(), set()]
    mismatches = [0, 0, 0]
    nan_changes = [0, 0]
    distinct_nans = [set(), set()]
    for i, (word,) in enumerate(struct.iter_unpack("<I", raw)):
        row, lane = divmod(i, LANES)
        partner = (row + len(cases) // 2) % len(cases)
        case_ids = (row, partner) if lane % 2 == 0 else (partner, row)
        assert word != SENTINEL
        for half, case_id in enumerate(case_ids):
            arithmetic = half == 0 or packed
            expected = cases[case_id][(3 + mode) if arithmetic else 2]
            actual = word >> (16 * half) & 0xffff
            if actual == expected:
                continue
            if arithmetic and 0x7c00 < (actual & 0x7fff) and 0x7c00 < (expected & 0x7fff):
                nan_changes[half] += 1
                distinct_nans[half].add(case_id)
                continue
            column = half if arithmetic else 2
            mismatches[column] += 1
            wrong[column].add(case_id)
    return mismatches, list(map(len, wrong)), nan_changes, list(map(len, distinct_nans))


def check_driver_trace(log, revision):
    # Ignore startup shaders. The D3D12 adapter is printed before any fixture PSO.
    text = log.read_text(errors="replace")
    adapter = re.search(r'^device=.*pci=1002:[0-9a-f]+ flags=0x0 luid=[0-9a-f:]+$', text, re.M)
    assert adapter, log
    attrs = ("workgroup_size", "api_subgroup_size", "min_subgroup_size", "max_subgroup_size")
    records = []
    for block in text[adapter.end():].split("\nshader: MESA_SHADER_COMPUTE\n")[1:]:
        label = re.search(r"^(lane-control) read back 0\.\.63|^(v_\w+_f16-r(?:ne|tz)) arithmetic=", block, re.M)
        if label is None:
            continue
        name = re.search(r"^name: ([0-9a-f]+\.dxil)$", block, re.M).group(1)
        values = [re.search(rf"^{attr}: ([\d, ]+)$", block, re.M).group(1) for attr in attrs]
        assert values == ["64, 1, 1", "64", "64", "64"], log
        for half in ("lo", "hi"):
            assert re.search(rf"^\s+v_mbcnt_{half}_u32_b32 v\d+, [^;]+;", block, re.M), log
        records.append([revision, label.group(1) or label.group(2), name, *values, "both"])
    return records


def write_tsv(path, header, rows):
    with path.open("w", newline="", encoding="utf-8") as out:
        table = csv.writer(out, delimiter="\t", lineterminator="\n")
        table.writerow(header)
        table.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dxc", default="dxc")
    parser.add_argument("--dxv", default="dxv")
    parser.add_argument("--runs", type=Path, default=HERE / "runs")
    parser.add_argument("--results", type=Path, default=HERE / "results")
    parser.add_argument("--require-radv-trace", action="store_true")
    parser.add_argument("--softfloat-checker", type=Path)
    args = parser.parse_args()
    cases = parse_cases()
    if args.softfloat_checker is not None:
        check_softfloat(cases, args.softfloat_checker.resolve())
    lanes = struct.pack("<64I", *range(64))
    rows, hashes, trace = [], [], []
    artifacts = {"original": [], "replay": []}

    with tempfile.TemporaryDirectory() as folder:
        for revision in ("original", "replay", "base"):
            run = args.runs / revision
            readback = run / "readback"
            if revision == "base" and not (readback / "lane-control.bin").exists():
                continue
            if args.require_radv_trace:
                wave_trace = check_driver_trace(run / "run.log", revision)
                if revision != "base":
                    assert len(wave_trace) == 7, (revision, wave_trace)
                trace.extend(wave_trace)
            raw = (readback / "lane-control.bin").read_bytes()
            assert raw == lanes
            dxil_sha = checked_dxil(readback / "lane-control.dxil", args, Path(folder))
            hashes.append([revision, "lane-control", dxil_sha, sha(raw)])
            if revision in artifacts:
                artifacts[revision].append(hashes[-1][1:])

            for mode, rounding in enumerate(MODES):
                for op in OPS:
                    label = f"{op}-{rounding}"
                    raw_path = readback / f"{label}.bin"
                    if revision == "base" and not raw_path.exists():
                        continue
                    raw = raw_path.read_bytes()
                    packed = op == OPS[-1]
                    counts = check_readback(raw, cases, packed, mode)
                    if revision != "base":
                        assert counts[0] == [0, 0, 0], (revision, label, counts)
                    checks = len(raw) // 4
                    rows.append([revision, op, rounding, len(cases), checks * (2 if packed else 1),
                                 0 if packed else checks, *(cell for group in counts for cell in group)])
                    dxil_sha = checked_dxil(readback / f"{label}.dxil", args, Path(folder))
                    hashes.append([revision, label, dxil_sha, sha(raw)])
                    if revision in artifacts:
                        artifacts[revision].append(hashes[-1][1:])

    args.results.mkdir(parents=True, exist_ok=True)
    write_tsv(args.results / "comparison.tsv",
              ["revision", "opcode", "rounding", "cases", "arithmetic_checks", "preserved_checks",
               "low_mismatch", "high_mismatch", "preserved_mismatch", "low_cases_mismatch",
               "high_cases_mismatch", "preserved_cases_mismatch", "nan_bits_low", "nan_bits_high",
               "nan_cases_low", "nan_cases_high"], rows)
    write_tsv(args.results / "hashes.tsv", ["revision", "shader", "dxil_sha256", "readback_sha256"], hashes)
    if trace:
        write_tsv(args.results / "radv-wave.tsv", ["revision", "shader", "radv_shader_name", "workgroup_size",
                  "api_subgroup_size", "min_subgroup_size", "max_subgroup_size", "native_mbcnt_lo_hi"], trace)
    print(f"Verified {len(rows)} arithmetic cells and {len(hashes)} DXIL/readback artifacts.")
    print(f"Corresponding original and replay DXIL and readback SHA-256 match: {artifacts['original'] == artifacts['replay']}.")


if __name__ == "__main__":
    main()
