"""Verify exactly the WARP candidate pass or the expected pre-fix assertion."""

import argparse
from itertools import product
from pathlib import Path
import re

POS, NEG = 0x3F800000, 0xBF800000
HALF, QUARTER, NEG_TWO = 0x3F000000, 0x3E800000, 0xC0000000
SAMPLES = []
for snan, quiet in ((0x7F812345, 0x7FC12345), (0xFF823456, 0xFFC23456)):
    SAMPLES.extend([
        ((snan, NEG, POS, 0), (NEG, NEG_TWO), POS),
        ((NEG, snan, POS, 0), (NEG, NEG_TWO), POS),
        ((NEG, POS, snan, 0), (NEG, NEG_TWO), quiet),
    ])
SAMPLES.extend([
    ((NEG, QUARTER, POS, 0), (QUARTER, HALF), QUARTER),
    ((NEG, 0, POS, 0), (0, 0), 0),
])


def expected_rows():
    for wave, scale, ieee in product((32, 64), (1, 2), (0, 1)):
        for inputs, off, on in SAMPLES:
            expected = on if ieee else off[scale - 1]
            yield (wave, ieee, scale, *inputs, expected)


def verify(log, role, returncode):
    [adapter] = re.findall(
        r"\bMED3_POSITION_ADAPTER (1414:008c) flags=(0x[0-9a-f]+) waves=(\d+)\.\.=(\d+) native_windows=true",
        log,
    )
    assert int(adapter[1], 16) & 2, adapter
    rows = []
    for record in re.findall(r"\bMED3_POSITION_CASE\t((?:[0-9a-f]+\t){8}[0-9a-f]+)", log):
        fields = record.split("\t")
        rows.append(tuple(int(word, 10 if i < 3 else 16) for i, word in enumerate(fields)))
    expected = list(expected_rows())
    if role == "candidate":
        assert returncode == 0, returncode
        assert len(rows) == len(expected) == 64, (len(rows), len(expected))
        assert "test result: ok. 1 passed;" in log
        [checks] = re.findall(r"\bMED3_POSITION_CHECKS (\d+)", log)
        assert int(checks) == len(rows), checks
        assert rows == [(*row, row[-1]) for row in expected]
        print(f"Verified {len(rows)} bit-exact results on native Microsoft WARP")
    else:
        assert returncode != 0, returncode
        assert "test result: FAILED. 0 passed; 1 failed;" in log
        assert "MED3_POSITION_CHECKS" not in log
        assert rows[:-1] == [(*row, row[-1]) for row in expected[:8]], rows
        assert len(rows) == 9 and rows[-1] == (*expected[8], NEG), rows[-1:]
        assert "got bf800000, expected 3f800000" in log
        print("Verified eight preceding results and the expected ninth pre-fix assertion on native WARP")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("role", choices=("baseline", "candidate"))
    parser.add_argument("returncode", type=int)
    args = parser.parse_args()
    verify(args.log.read_text(encoding="utf-8-sig"), args.role, args.returncode)
