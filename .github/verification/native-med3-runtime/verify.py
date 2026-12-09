"""Check each real WARP result and distinguish the expected baseline assertion."""

import argparse
from itertools import product
from pathlib import Path
import re

POS, NEG = 0x3F800000, 0xBF800000
SNAN, NEG_SNAN, QUIET_NEG = 0x7F812345, 0xFF823456, 0xFFC23456
SAMPLES = (
    ((SNAN, NEG, POS, 0), NEG),
    ((SNAN, NEG, POS, 1), POS),
    ((SNAN, NEG, POS, 0), NEG),
    ((SNAN, NEG, POS, 2), NEG),
    ((SNAN, NEG, POS, 3), POS),
    ((NEG, POS, NEG_SNAN, 0), NEG),
    ((NEG, POS, NEG_SNAN, 1), QUIET_NEG),
)


def expected_rows():
    for wave, observable in product((32, 64), ("med3", "mode")):
        for inputs, arithmetic in SAMPLES:
            value = arithmetic if observable == "med3" else inputs[3] & 1
            yield (wave, observable, *inputs, value)


def verify(log, role, status):
    [adapter] = re.findall(
        r"\bMED3_RUNTIME_ADAPTER (1414:008c) flags=(0x[0-9a-f]+) waves=(\d+)\.\.=(\d+) native_windows=true",
        log,
    )
    assert int(adapter[1], 16) & 2, adapter
    records = re.findall(
        r"\bMED3_RUNTIME_CASE\t(\d+)\t(med3|mode)\t((?:[0-9a-f]{8}\t){5}[0-9a-f]{8})",
        log,
    )
    rows = [(int(wave), observable, *(int(value, 16) for value in raw.split("\t")))
            for wave, observable, raw in records]
    expected = list(expected_rows())
    if role == "candidate":
        assert status == 0, status
        assert "test result: ok. 1 passed;" in log
        [checks] = re.findall(r"\bMED3_RUNTIME_CHECKS (\d+)", log)
        assert len(rows) == int(checks) == len(expected) == 28
        assert rows == [(*row, row[-1]) for row in expected]
        print(f"Verified {len(rows)} raw MED3/MODE results on native Microsoft WARP")
    else:
        assert status != 0, status
        assert "test result: FAILED. 0 passed; 1 failed;" in log
        assert "MED3_RUNTIME_CHECKS" not in log
        assert rows == [(*expected[0], NEG), (*expected[1], NEG)], rows
        assert "got bf800000, expected 3f800000" in log
        print("Verified the first dispatch and the expected second-dispatch baseline failure on native WARP")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("role", choices=("baseline", "candidate"))
    parser.add_argument("status", type=int)
    args = parser.parse_args()
    verify(args.log.read_text(encoding="utf-8-sig"), args.role, args.status)
