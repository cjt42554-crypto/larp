"""Compare WARP readback to fused and separately rounded binary32 arithmetic."""

import csv
from pathlib import Path
import sys

from fp_oracle import cases, equal, model


variants = ("mad", "precise-mad", "precise-separate")
path = Path(sys.argv[1])
with path.open(encoding="utf-8") as file:
    data = list(csv.DictReader(file, delimiter="\t"))
vectors = cases()
assert len(data) == len(variants) * len(vectors) == 393

print("DXIL_SCORE\tvariant\tfinite_fused\tfinite_separate\tzero_fused\tzero_separate\tpositive_witness\tnegative_witness")
separate_finite = None
for variant in variants:
    rows = [row for row in data if row["path"] == variant]
    assert len(rows) == len(vectors) == 131
    finite_fused = finite_separate = zero_fused = zero_separate = 0
    for i, ((label, expected_args), row) in enumerate(zip(vectors, rows, strict=True)):
        args = tuple(int(row[name], 16) for name in "abc")
        assert int(row["case"]) == i and args == expected_args, (variant, i, row)
        actual = int(row["result"], 16)
        fused = equal(model(*args, fused=True, legacy=False), actual)
        separate = equal(model(*args, fused=False, legacy=False), actual)
        if label.startswith("zero-"):
            zero_fused += fused
            zero_separate += separate
        else:
            finite_fused += fused
            finite_separate += separate
    print(
        "DXIL_SCORE",
        variant,
        f"{finite_fused}/51",
        f"{finite_separate}/51",
        f"{zero_fused}/80",
        f"{zero_separate}/80",
        rows[0]["result"],
        rows[1]["result"],
        sep="\t",
    )
    if variant == "precise-separate":
        separate_finite = finite_separate

print(path.read_text(encoding="utf-8"), end="")
assert separate_finite == 51, "The explicit multiply and add control differs from the finite reference"
