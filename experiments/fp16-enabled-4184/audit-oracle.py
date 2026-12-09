#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Cross-check the in-tree i128 half FMA oracle with an independent rational model."""

import argparse
import csv
from fractions import Fraction
from pathlib import Path
from random import Random
import re
import subprocess
from tempfile import TemporaryDirectory


def two_to(power):
    return Fraction(2) ** power


def numeric(bits):
    exponent, fraction = divmod(bits & 0x7fff, 1024)
    result = fraction * two_to(-24) if exponent == 0 else (1024 + fraction) * two_to(exponent - 25)
    return -result if bits & 0x8000 else result


def is_nan(bits):
    return bits & 0x7fff > 0x7c00


def is_inf(bits):
    return bits & 0x7fff == 0x7c00


def expect(triple, truncate):
    a, b, c = triple
    product_neg = bool((a ^ b) & 0x8000)
    if any(is_nan(bits) for bits in triple):
        return 0x7e00
    if is_inf(a) or is_inf(b):
        if (a & 0x7fff) == 0 or (b & 0x7fff) == 0 or (is_inf(c) and product_neg != bool(c & 0x8000)):
            return 0x7e00
        return 0xfc00 if product_neg else 0x7c00
    if is_inf(c):
        return c
    exact = numeric(a) * numeric(b) + numeric(c)
    if exact == 0:
        return 0x8000 if product_neg and c == 0x8000 else 0
    absolute = abs(exact)
    exponent = absolute.numerator.bit_length() - absolute.denominator.bit_length()
    if absolute < two_to(exponent):
        exponent -= 1
    spacing_exponent = max(exponent, -14) - 10
    scaled = absolute / two_to(spacing_exponent)
    significand = int(scaled) if truncate else round(scaled)
    encoded = ((spacing_exponent + 24) << 10) + significand
    encoded = min(encoded, 0x7bff if truncate else 0x7c00)
    return encoded | (0x8000 if exact < 0 else 0)


def oracle_from_tree(shader_test_file):
    text = shader_test_file.read_text()
    match = re.search(r"^mod half_fma_reference \{\n.*?^\}\n", text, re.M | re.S)
    if match is None:
        raise ValueError("Could not locate the reference module in the instrumented tree")
    return match.group()


def read_native(folder):
    by_mode = []
    for rounding in ("rne", "rtz"):
        with (folder / f"{rounding}-keep-readback.tsv").open(newline="") as file:
            by_mode.append(list(csv.DictReader(file, delimiter="\t")))
    return by_mode


def words(triple):
    return f"{triple[0]:04x} {triple[1]:04x} {triple[2]:04x}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("buffer_tests_rs", type=Path,
                        help="crates/larp-shader/src/emit/buffer_tests.rs after applying the test patch")
    parser.add_argument("--rustc", default="rustc")
    parser.add_argument("--native-dir", type=Path, help="the previously published gfx1036 guest-isa/readbacks")
    args = parser.parse_args()
    text = args.buffer_tests_rs.read_text()
    target = text[text.index("fn fused_half_multiply_add_rounds_once()"):].split("let sources", 1)[0]
    fixtures = [tuple(int(x, 16) for x in m) for m in re.findall(r"\[(0x[0-9a-f]+), (0x[0-9a-f]+), (0x[0-9a-f]+)\]", target)]
    assert len(fixtures) >= 32, len(fixtures)
    triples = list(fixtures)
    # One sweep makes the exact product-input and addend conversions cover
    # every half encoding. A second pack covers cancellation and wide exponents.
    triples.extend((x, 0x3c00, 0x8000) for x in range(65536))
    rng = Random(4184)
    for _ in range(12000):
        a, b, c = [rng.randrange(65536) for _ in range(3)]
        triples.extend(((a, b, c), (0x3c00, a, a ^ 0x8000)))

    by_mode = read_native(args.native_dir) if args.native_dir else []
    native_rows = [[tuple(int(row[key], 16) for key in ("a", "b", "c")) for row in rows] for rows in by_mode]
    assert not native_rows or native_rows[0] == native_rows[1]
    if native_rows:
        triples.extend(native_rows[0])
    triples = list(dict.fromkeys(triples))
    driver = '''
use std::io::{self, BufRead};

fn main() {
    for line in io::stdin().lock().lines() {
        let triple: Vec<_> = line.unwrap().split_whitespace()
            .map(|word| u16::from_str_radix(word, 16).unwrap()).collect();
        let t = triple.try_into().unwrap();
        let rne = half_fma_reference::fma(t, half_fma_reference::Rounding::NearestEven);
        let rtz = half_fma_reference::fma(t, half_fma_reference::Rounding::TowardZero);
        println!("{rne:04x} {rtz:04x}");
    }
}
'''
    with TemporaryDirectory(prefix="half-fma-oracle-") as scratch:
        source = Path(scratch) / "oracle.rs"
        source.write_text(oracle_from_tree(args.buffer_tests_rs) + driver)
        exe = Path(scratch) / "oracle"
        subprocess.run([args.rustc, "--edition", "2024", "-O", str(source), "-o", str(exe)], check=True)
        results = subprocess.check_output([str(exe)], input="\n".join(map(words, triples)) + "\n", text=True)
    rows = [tuple(int(x, 16) for x in line.split()) for line in results.splitlines()]
    assert len(rows) == len(triples)
    for triple, got in zip(triples, rows, strict=True):
        expected = (expect(triple, False), expect(triple, True))
        assert expected == got, (words(triple), expected, got)
    print(f"Rational arithmetic agreed for {len(triples):,} distinct triples, {len(triples)*2:,} mode results.")
    print(f"All {len(fixtures)} triples in the enabled GPU fixture were included.")

    compare = lambda want, actual: want == actual or (is_nan(want) and actual & 0x7e00 == 0x7e00)
    counts = 0
    result_by_triple = dict(zip(triples, rows, strict=True))
    for mode, (native_inputs, readback) in enumerate(zip(native_rows, by_mode, strict=True)):
        for index, row in enumerate(readback):
            assert int(row["index"]) == index
            expected = result_by_triple[native_inputs[index]][mode]
            expected_high = result_by_triple[native_inputs[int(row["packed_high_index"])]][mode]
            fields = ("fma", "fmac", "packed_low", "packed_high")
            assert int(row["mode_b10"], 16) == (0x2f0 if mode == 0 else 0x2fc)
            for key, want in zip(fields, (expected, expected, expected, expected_high), strict=True):
                actual = int(row[key], 16)
                assert compare(want, actual), (mode, index, key, want, actual)
                counts += 1
    if counts:
        print(f"All {counts:,} archived gfx1036 results in keep-denorm mode also matched the Rust oracle.")
    print("NaN payload and sign do not enter the hardware comparison. Other arithmetic values match exactly.")


if __name__ == "__main__":
    main()
