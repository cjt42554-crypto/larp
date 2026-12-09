#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check readback coverage and classify native/translated arithmetic differences."""

import argparse
from collections import Counter
import csv
from itertools import product
from pathlib import Path

from cases import cases


HERE = Path(__file__).resolve().parent
INPUTS = dict(cases())
CASE_INDEX = {name: index for index, name in enumerate(INPUTS)}
NATIVE_OPS = ("med3", "min3", "min_ab", "max_ab", "nested_min", "nested_med")


def bit_class(value):
    magnitude = value & 0x7fff_ffff
    if magnitude > 0x7f80_0000:
        return "nan"
    if magnitude == 0x7f80_0000:
        return "infinity"
    if magnitude == 0:
        return "zero"
    if magnitude < 0x0080_0000:
        return "subnormal"
    return "normal"


def native_rows(path, clamp_modes, denorm_modes):
    results = {}
    with path.open() as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            wave, ieee, clamp, denorm = (int(row[k]) for k in (
                "wave", "requested_ieee", "requested_dx10", "requested_denorm"))
            name = row["case"]
            key = (wave, ieee, clamp, denorm, name)
            assert key not in results, key
            assert int(row["lane"]) == CASE_INDEX[name] % wave, key
            mode = int(row["mode"], 16)
            assert ((mode >> 9) & 1, (mode >> 8) & 1, (mode >> 4) & 3) == (ieee, clamp, denorm), key
            assert mode & 0x0f == 0, (key, "round to nearest even")
            triple = tuple(int(row[k], 16) for k in "abc")
            assert triple == INPUTS[name], key
            values = tuple(int(row[k], 16) for k in NATIVE_OPS)
            med, least, _, _, nested_min, nested_med = values
            assert least == nested_min, key
            expected = nested_min if any(bit_class(v) == "nan" for v in triple) else nested_med
            assert med == expected, key
            results[key] = values
    assert set(results) == set(product((32, 64), (0, 1), clamp_modes, denorm_modes, INPUTS))
    return results


def translated_rows(path):
    results = {}
    with path.open() as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            key = (int(row["guest_wave"]), row["case"])
            assert key not in results, key
            assert tuple(int(row[k], 16) for k in "abc") == INPUTS[key[1]], key
            results[key] = int(row["med3"], 16)
    assert set(results) == set(product((32, 64), INPUTS))
    return results


def difference(native, translated):
    if native == translated:
        return "exact"
    x, y = bit_class(native), bit_class(translated)
    if x == y == "nan":
        return "both_nan_bits"
    if "nan" in (x, y):
        return "nan_vs_number"
    if x == y == "zero":
        return "zero_sign"
    if x == "subnormal" and y == "zero":
        return "subnormal_to_zero"
    return "other_numeric"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", default=HERE / "hip.tsv", type=Path)
    parser.add_argument("--explicit", type=Path)
    parser.add_argument("--translated", type=Path)
    args = parser.parse_args()
    native = native_rows(args.native, (0, 1), range(4))
    assert all(values == native[32, i, c, d, name] for (_, i, c, d, name), values in native.items())
    assert all(values == native[w, i, 0, d, name] for (w, i, _, d, name), values in native.items())
    assert all(values[0] == native[w, i, c, d & 1, name][0] for (w, i, c, d, name), values in native.items())
    print(f"native\t{len(native)} rows\t{len(INPUTS)} inputs\tnetwork/wave/clamp checks passed")

    if args.explicit:
        explicit = native_rows(args.explicit, (0,), (0,))
        assert all(values == native[key] for key, values in explicit.items())
        print(f"explicit\t{len(explicit)} rows\tMODE/readback matches descriptor-only results")

    if not args.translated:
        return
    translated = translated_rows(args.translated)
    assert all(value == translated[32, name] for (_, name), value in translated.items())
    print(f"translated\t{len(translated)} rows\tguest wave variants agree")
    columns = ("exact", "both_nan_bits", "nan_vs_number", "zero_sign", "subnormal_to_zero", "other_numeric")
    print("\t".join(("ieee", "fp32_denorm", *columns)))
    for ieee, denorm in product((0, 1), range(4)):
        tally = Counter(difference(native[32, ieee, 0, denorm, name][0], translated[32, name]) for name in INPUTS)
        print("\t".join(str(n) for n in (ieee, denorm, *(tally[c] for c in columns))))

    print("case\ta\tb\tc\tnative_ieee0_denorm0\tnative_ieee1_denorm0\ttranslated")
    for name, triple in INPUTS.items():
        if name.startswith(("qnan-zeros.", "snan-numbers.", "snan-zeros.")):
            values = (*triple, native[32, 0, 0, 0, name][0], native[32, 1, 0, 0, name][0], translated[32, name])
            print("\t".join((name, *(f"{v:08x}" for v in values))))


if __name__ == "__main__":
    main()
