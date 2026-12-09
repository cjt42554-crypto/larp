"""Compare HIP readbacks to exact integer arithmetic and Berkeley SoftFloat."""

import argparse
from collections import Counter
import csv
from itertools import product
from pathlib import Path
import struct
from subprocess import run

from build import DENORMS, MODES
from f16_oracle import _fused_units, _significand, fma_bits, f32_then_f16_bits, is_nan, is_subnormal, matches
from read import save_csv


INSTS = ("fma", "fmac", "packed_low", "packed_high")
MIN_NORMAL_UNITS = 1 << 34  # 2**-14 in the oracle's units of 2**-48.


def read_tsv(path):
    with path.open() as stream:
        return tuple(csv.DictReader(stream, delimiter="\t"))


def flush_value(value):
    return value & 0x8000 if is_subnormal(value) else value


def operated_inputs(operands, denorm):
    return tuple(map(flush_value, operands)) if (denorm & 1) == 0 else operands


def expected(operands, rounding, denorm, independently_checked):
    v = operated_inputs(operands, denorm)
    rounded, reports_underflow = independently_checked[v, rounding]
    normal = fma_bits(*v, rounding)
    assert matches(rounded, normal), (v, rounding, rounded, normal)
    if denorm & 2:
        return normal, normal, normal
    exact, _ = _fused_units(*v)
    mag = abs(exact)
    shift = max(0, mag.bit_length() - 11)
    unbounded = _significand(mag, shift, rounding) << shift
    signed_zero = normal & 0x8000
    exact_tiny = signed_zero if 0 < mag < MIN_NORMAL_UNITS else normal
    precision_tiny = signed_zero if 0 < unbounded < MIN_NORMAL_UNITS else normal
    softfloat_tiny = signed_zero if reports_underflow or is_subnormal(rounded) else rounded
    assert matches(precision_tiny, softfloat_tiny), (v, rounding, precision_tiny, softfloat_tiny)
    return flush_value(normal), exact_tiny, precision_tiny


def input_words(row):
    return tuple(int(row[key], 16) for key in ("a", "b", "c"))


def softfloat(oracle_exe, triples):
    values = sorted(triples)
    chunks = b"".join(struct.pack("<3H", *a) for a in values)
    payload = run([oracle_exe], input=chunks, check=True, capture_output=True).stdout
    table = {}
    for row, result in zip(values, struct.iter_unpack("<4H", payload), strict=True):
        table[row, "rne"] = result[:2]
        table[row, "rtz"] = result[2:]
    return table


def check_controls(path, mode, round_code, denorm):
    rows = {row["case"]: row for row in read_tsv(path)}
    cases = {
        "normal-half-tie": (0x3C02 if round_code == 0 else 0x3C01),
        "source-keep": (0x0400 if denorm & 1 else 0),
        "result-keep": (1 if denorm & 2 else 0),
    }
    assert set(rows) == set(cases)
    for label, expected in cases.items():
        row = rows[label]
        assert int(row["mode_b10"], 16) == mode
        values = tuple(int(row[key], 16) for key in ("scalar", "packed_low", "packed_high"))
        assert values == (expected, expected, expected | 0x8000), (path, label, values)


def read_fixture(path):
    vectors = []
    for line in path.read_text().splitlines():
        if not line.startswith("#"):
            a, b, c, rn, rz = map(lambda v: int(v, 16), line.split())
            vectors.append(((a, b, c), rn, rz))
    return vectors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("readbacks", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("boundary", type=Path)
    parser.add_argument("softfloat_exe", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir()
    vectors = read_fixture(args.fixture)
    operand_table = [row[0] for row in vectors]
    boundary = read_tsv(args.boundary)
    unique = set(operand_table) | {input_words(row) for row in boundary}
    soft_input = {operated_inputs(row, denorm) for row in unique for denorm in (0, 3)}
    independent = softfloat(args.softfloat_exe.resolve(), soft_input)
    for v, mode in product(soft_input, MODES.values()):
        assert matches(fma_bits(*v, mode), independent[v, mode][0]), (v, mode)

    for (v, rn, rz) in vectors:
        assert matches(rn, independent[v, "rne"][0]) and matches(rz, independent[v, "rtz"][0])

    witness_rows = []
    sums = []
    counts = Counter()
    sensitive = Counter()
    for round_code, denorm_code in product(MODES, DENORMS):
        rounding, denorm = MODES[round_code], DENORMS[denorm_code]
        name = f"{rounding}-{denorm}"
        mode = 0x230 | round_code << 2 | denorm_code << 6
        check_controls(args.readbacks / f"{name}-controls.tsv", mode, round_code, denorm_code)
        rows = read_tsv(args.readbacks / f"{name}-readback.tsv")
        assert len(rows) == len(vectors)
        stats = {op: Counter() for op in INSTS}
        for i, row in enumerate(rows):
            hi = (i + 997) % len(rows)
            assert (int(row["index"]), int(row["packed_high_index"])) == (i, hi)
            assert input_words(row) == operand_table[i]
            assert int(row["mode_b10"], 16) == mode
            for op in INSTS:
                j = hi if op == "packed_high" else i
                v = operand_table[j]
                final_bits, exact_tiny, precision_tiny = expected(v, rounding, denorm_code, independent)
                got = int(row[op], 16)
                stats[op]["finite"] += all((x & 0x7fff) < 0x7c00 for x in v)
                stats[op]["nan_results"] += is_nan(got)
                stats[op]["nan_payload_only"] += got != precision_tiny and is_nan(got) and is_nan(precision_tiny)
                stats[op]["differ_final"] += not matches(final_bits, got)
                stats[op]["differ_exact"] += not matches(exact_tiny, got)
                stats[op]["differ_precision"] += not matches(precision_tiny, got)
                if denorm == "keep":
                    counts[rounding, op] += not matches(independent[v, rounding][0], got)
                    sensitive[rounding, op] += not matches(f32_then_f16_bits(*v, rounding), got)
                    if j < 3:
                        witness_rows.append((f"issue-{j + 1}", name, op, *(f"{x:04x}" for x in v),
                                             f"{precision_tiny:04x}", f"{got:04x}"))
        for op, values in stats.items():
            sums.append((name, op, len(rows), values["finite"], values["nan_results"], values["nan_payload_only"],
                         values["differ_final"], values["differ_exact"], values["differ_precision"]))
    save_csv(args.output / "summary.tsv", ("mode", "instruction", "pairs", "finite_inputs", "nan_results",
             "nan_payload_only_vs_python", "mismatch_ftz_by_final_bits", "mismatch_ftz_by_exact_value",
             "mismatch_ftz_by_precision_only_rounding"), sums)

    boundary_summary = []
    for row in boundary:
        mode = row["mode"]
        rounding, policy = mode.split("-", 1)
        denorm = {"keep": 3, "flush-out": 1}[policy]
        v = input_words(row)
        final_bits, exact_tiny, precision_tiny = expected(v, rounding, denorm, independent)
        boundary_summary.append((mode, row["case"], *(f"{x:04x}" for x in v), f"{final_bits:04x}",
                                 f"{exact_tiny:04x}", f"{precision_tiny:04x}", row["fma"],
                                 int(len({final_bits, exact_tiny, precision_tiny}) > 1)))
        for op in INSTS:
            actual = int(row[op], 16)
            assert actual == precision_tiny, (mode, row["case"], op, actual, precision_tiny)
            if row["case"].startswith("prior-host-") and policy == "keep":
                witness_rows.append((row["case"], mode, op, *(f"{x:04x}" for x in v),
                                     f"{precision_tiny:04x}", f"{actual:04x}"))
    save_csv(args.output / "boundaries.tsv", ("mode", "case", "a", "b", "c",
             "reference_ftz_by_final_bits", "reference_ftz_by_exact_value", "reference_ftz_by_precision_only_rounding",
             "actual_fma", "distinguishes_ftz"),
             boundary_summary)
    save_csv(args.output / "witnesses.tsv", ("case", "mode", "instruction", "a", "b", "c", "expected", "actual"),
             witness_rows)
    print("SoftFloat and exact integer concordance", len(soft_input), "distinct inputs per rounding mode")
    print("SoftFloat mismatches, no flush", dict(counts))
    print("f32 then f16 mismatches, no flush", dict(sensitive))
    print("Supplemental boundary rows that distinguish the flush model",
          sum(record[-1] for record in boundary_summary))
    assert not any(row[-1] for row in sums), "some corpus results differ from precision-only tininess"


if __name__ == "__main__":
    main()
