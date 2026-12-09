"""Validate MED3 readback coverage and score against the fixed native references."""

import argparse
from collections import Counter
import csv
from itertools import product
from pathlib import Path
import sys

MODES = ("untouched", "off", "on")
DENORMS = ("0", "3")
CLASSES = ("exact", "nan_bits", "nan_class", "zero_sign", "numeric")
HEADER = "configuration\tguest_wave\tshape\tieee\tcase\ta\tb\tc\tmed3"


def data(path):
    with path.open() as source:
        yield from csv.DictReader(source, delimiter="\t")


def load_fixture(directory):
    vectors = {(row["shape"], row["case"]): tuple(int(row[k], 16) for k in "abc")
               for row in data(directory / "vectors.tsv")}
    native = {(row["shape"], row["case"], row["ieee"], row["denorm"]): int(row["med3"], 16)
              for row in data(directory / "native-gfx1036.tsv")}
    assert len(vectors) == 1256 and sum(shape == "dynamic" for shape, _ in vectors) == 185
    assert len({shape for shape, _ in vectors}) == 13
    assert set(native) == {(shape, name, mode, denorm)
                           for shape, name in vectors for mode, denorm in product(("off", "on"), DENORMS)}
    return vectors, native


def load_readback(path, vectors):
    results = {}
    for row in data(path):
        assert row["configuration"] == "0" and row["guest_wave"] == "32", row
        shape, label, mode = (row[column] for column in ("shape", "case", "ieee"))
        assert vectors[shape, label] == tuple(int(row[k], 16) for k in "abc"), row
        key = shape, label, mode
        assert key not in results, key
        results[key] = int(row["med3"], 16)
    assert set(results) == {(shape, label, mode) for shape, label in vectors for mode in MODES}, path
    return results


def diff_class(expected, actual):
    if expected == actual:
        return "exact"
    a = (actual & 0x7fff_ffff) > 0x7f80_0000
    b = (expected & 0x7fff_ffff) > 0x7f80_0000
    if a and b:
        return "nan_bits"
    if a or b:
        return "nan_class"
    if ((expected | actual) & 0x7fff_ffff) == 0:
        return "zero_sign"
    return "numeric"


def finite(values):
    return all((bits & 0x7f80_0000) != 0x7f80_0000 for bits in values)


def score(results, vectors, native):
    for shape, mode, denorm in product(sorted({shape for shape, _ in vectors}), ("off", "on"), DENORMS):
        cases = [(label, inputs) for (path, label), inputs in vectors.items() if path == shape]
        scores, finite_scores = Counter(), Counter()
        for label, bits in cases:
            category = diff_class(native[shape, label, mode, denorm], results[shape, label, mode])
            scores[category] += 1
            if finite(bits):
                finite_scores[category] += 1
        yield (shape, mode, denorm, len(cases), *(scores[k] for k in CLASSES),
               sum(finite_scores.values()), *(finite_scores[k] for k in CLASSES))


SCORE_HEADER = (
    "shape", "ieee", "native_denorm", "total", *CLASSES, "finite",
    *(f"finite_{c}" for c in CLASSES),
)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("readback", type=Path)
    parser.add_argument("--fixture", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    vectors, native = load_fixture(args.fixture)
    results = load_readback(args.readback, vectors)
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(SCORE_HEADER)
    writer.writerows(score(results, vectors, native))
