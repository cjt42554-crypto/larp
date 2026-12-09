#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate a replay's emitted DXIL and compare it with the previous wave64 run."""

import argparse
from pathlib import Path
import struct
import tempfile

from verify import (HERE, LANES, MODES, OPS, check_driver_trace, check_readback,
                    checked_dxil, parse_cases, sha, write_tsv)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", type=Path, help="prior run's readback directory")
    parser.add_argument("emitted", type=Path, help="new CPU-emitted DXIL directory")
    parser.add_argument("--readback", type=Path, help="new D3D12 run's readback directory")
    parser.add_argument("--radv-log", type=Path, help="capture from the new hardware run")
    parser.add_argument("--dxc", default="dxc")
    parser.add_argument("--dxv", default="dxv")
    parser.add_argument("--results", type=Path, default=HERE / "results")
    args = parser.parse_args()

    control = "lane-control"
    cells = [control, *(f"{op}-{mode}" for mode in MODES for op in OPS)]
    rows = []
    with tempfile.TemporaryDirectory() as scratch:
        for name in cells:
            initial = args.previous / f"{name}.dxil"
            emitted = args.emitted / f"{name}.dxil"
            old_sha = sha(initial.read_bytes())
            emitted_sha = checked_dxil(emitted, args, Path(scratch))
            row = [name, old_sha, emitted_sha, old_sha == emitted_sha]
            if args.readback is not None:
                loaded = args.readback / f"{name}.dxil"
                assert loaded.read_bytes() == emitted.read_bytes(), loaded
                raw = (args.readback / f"{name}.bin").read_bytes()
                previous_raw = (args.previous / f"{name}.bin").read_bytes()
                row.extend([sha(previous_raw), sha(raw), previous_raw == raw])
                if name == control:
                    assert raw == struct.pack("<64I", *range(LANES))
            rows.append(row)

    args.results.mkdir(parents=True, exist_ok=True)
    header = ["shader", "previous_dxil_sha256", "replay_dxil_sha256", "dxil_identical"]
    if args.readback is not None:
        header += ["previous_readback_sha256", "replay_readback_sha256", "readback_identical"]
    write_tsv(args.results / "replay-hashes.tsv", header, rows)
    same = sum(row[3] for row in rows)
    print(f"Validated {len(rows)} replay DXIL containers. {same} byte-identical to the previous replay.")

    if args.readback is not None:
        cases = parse_cases()
        matrix = []
        for rounding, mode in enumerate(MODES):
            for op in OPS:
                raw = (args.readback / f"{op}-{mode}.bin").read_bytes()
                packed = op == OPS[-1]
                mismatches, distinct, nan_bits, nan_cases = check_readback(raw, cases, packed, rounding)
                lanes = len(raw) // 4
                matrix.append([op, mode, len(cases), lanes * (2 if packed else 1), 0 if packed else lanes,
                               *mismatches, *distinct, *nan_bits, *nan_cases])
        write_tsv(args.results / "replay-comparison.tsv",
                  ["opcode", "rounding", "cases", "arithmetic_checks", "preserved_checks", "low_mismatch",
                   "high_mismatch", "preserved_mismatch", "low_cases_mismatch", "high_cases_mismatch",
                   "preserved_cases_mismatch", "nan_bits_low", "nan_bits_high", "nan_cases_low", "nan_cases_high"],
                  matrix)
        assert all(row[5:8] == [0, 0, 0] for row in matrix), matrix
        print(f"Verified the full correctness matrix. {sum(row[6] for row in rows)} matching readback artifacts.")

    if args.radv_log is not None:
        trace = check_driver_trace(args.radv_log, "current-replay")
        assert set(row[1] for row in trace) == set(cells) and len(trace) == len(cells), trace
        write_tsv(args.results / "replay-radv-wave.tsv", ["revision", "shader", "radv_shader_name", "workgroup_size",
                  "api_subgroup_size", "min_subgroup_size", "max_subgroup_size", "native_mbcnt_lo_hi"], trace)
        print(f"Confirmed fixed subgroup size 64 and native lane counting for {len(trace)} compiled PSOs.")


if __name__ == "__main__":
    main()
