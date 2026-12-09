"""Independently score native WARP words using the physical RDNA2 reference."""

import argparse
import csv
from hashlib import sha256
from pathlib import Path
import re


def is_nan(bits):
    return (bits & 0x7FFFFFFF) > 0x7F800000


def matches(actual, expected):
    return actual == expected or (is_nan(actual) and is_nan(expected))


def reference():
    with Path(__file__).with_name("native-nine.tsv").open(newline="") as file:
        return [
            (name, *(int(value, 16) for value in (a, b, c, off, on)))
            for name, a, b, c, off, on in list(csv.reader(file, delimiter="\t"))[1:]
        ]


def verify(log, role, status):
    [adapter] = re.findall(
        r"\bMED3_CLASSES_ADAPTER (1414:008c) flags=(0x[0-9a-f]+) waves=(\d+)\.\.=(\d+) native_windows=true",
        log,
    )
    assert int(adapter[1], 16) & 2, adapter
    cases = reference()
    assert len(cases) == 9
    expected_rows = [
        (wave, ieee, name, a, b, c, (off, on)[ieee])
        for wave in (32, 64)
        for ieee in (0, 1)
        for name, a, b, c, off, on in cases
    ]
    records = re.findall(
        r"\bMED3_CLASSES_CASE\t(32|64)\t([01])\t((?:[0-9a-f]{8}\t){5})([01])",
        log,
    )
    shaders = re.findall(r"\bMED3_CLASSES_DXV (wave(?:32|64)-ieee[01]\.dxil) ([1-9]\d*) ([a-f0-9]{64})", log)
    if role == "candidate":
        assert status == 0, status
        assert "test result: ok. 1 passed;" in log
        [checks] = re.findall(r"\bMED3_CLASSES_CHECKS (\d+)", log)
        assert len(records) == int(checks) == len(expected_rows) == 36
        assert {name for name, _, _ in shaders} == {
            f"wave{wave}-ieee{mode}.dxil" for wave in (32, 64) for mode in (0, 1)
        }
        assert len(shaders) == 4
    else:
        assert status != 0, status
        assert "test result: FAILED. 0 passed; 1 failed;" in log
        assert "MED3_CLASSES_CHECKS" not in log
        assert len(records) == 10
        assert "got ff800000, expected 7f800000" in log
        assert {name for name, _, _ in shaders} == {"wave32-ieee0.dxil", "wave32-ieee1.dxil"}
        assert len(shaders) == 2

    rows = []
    for index, record in enumerate(records):
        wave, ieee, raw, status = record
        a, b, c, declared, actual = (int(value, 16) for value in raw.rstrip("\t").split("\t"))
        want_wave, want_ieee, name, want_a, want_b, want_c, native = expected_rows[index]
        assert (int(wave), int(ieee), a, b, c) == (want_wave, want_ieee, want_a, want_b, want_c)
        assert matches(declared, native), (record, name, native)
        passed = matches(actual, native)
        assert int(status) == passed, (record, name, native)
        if role == "baseline" and index == 9:
            assert not passed and actual == 0xFF800000 and native == 0x7F800000, record
        else:
            assert passed, (record, name, native)
        rows.append(
            f"{wave}\t{ieee}\t{name}\t{a:08x}\t{b:08x}\t{c:08x}\t{native:08x}\t{actual:08x}\t{status}"
        )
    result = "guest_wave\tieee\tcase\ta\tb\tc\tnative\twarp\tmatch\n" + "\n".join(rows) + "\n"
    print(f"MED3_CLASSES_READBACK {len(rows)} {sha256(result.encode()).hexdigest()}")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("role", choices=("baseline", "candidate"))
    parser.add_argument("status", type=int)
    parser.add_argument("--tsv", type=Path)
    args = parser.parse_args()
    result = verify(args.log.read_text(encoding="utf-8-sig"), args.role, args.status)
    if args.tsv:
        args.tsv.write_bytes(result.encode())
