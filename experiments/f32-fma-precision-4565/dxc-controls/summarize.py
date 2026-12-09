"""Compute independent fused/separate agreement for each shader variant."""

import csv
from pathlib import Path
import sys
from fp_oracle import cases, equal, model

HERE = Path(__file__).resolve().parent
PATHS = {
    "d3d12-radeon": ("mad", "precise-mad", "precise-separate"),
    "d3d12-nvidia": ("mad", "precise-mad", "precise-separate"),
}


def read_tsv(path):
    with path.open() as file:
        return tuple(csv.DictReader(file, delimiter="\t"))


def score(rows, output):
    vectors = cases()
    assert len(rows) == len(vectors) == 131
    fused_hits = [0, 0]
    separate_hits = [0, 0]
    for i, ((_, inputs), row) in enumerate(zip(vectors, rows, strict=True)):
        values = tuple(int(row[k], 16) for k in "abc")
        assert values == inputs, (i, values, inputs)
        got = int(row[output], 16)
        fused = model(*values, fused=True, legacy=False)
        separate = model(*values, fused=False, legacy=False)
        fused_hits[i >= 51] += equal(got, fused)
        separate_hits[i >= 51] += equal(got, separate)
    return fused_hits[0], separate_hits[0], fused_hits[1], separate_hits[1]


directory = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
print("adapter_path\tvariant\tfinite_fused_of_51\tfinite_separate_of_51\tzero_fused_of_80\tzero_separate_of_80")
for path, variants in PATHS.items():
    rows = read_tsv(directory / f"{path}.tsv")
    for variant in variants:
        values = score(tuple(row for row in rows if row["path"] == variant), "result")
        print(path, variant, *values, sep="\t")
for variant in ("ordinary", "precise"):
    rows = read_tsv(directory / f"vulkan-radv-{variant}.tsv")
    for output in ("glsl_fma", "fma_khr", "separate"):
        print(f"vulkan-radv-{variant}", output, *score(rows, output), sep="\t")
