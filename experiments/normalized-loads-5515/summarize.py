"""Check one adapter's results and output numeric fields only."""

import argparse
from pathlib import Path
import re

FORMATS = [(1, 8, False), (2, 8, True), (50, 10, False),
           (51, 10, True), (7, 16, False), (8, 16, True)]
HEADER = ("revision", "adapter", "format", "bits", "signed", "checked",
          "different", "dxil_bytes", "first_code", "actual", "expected")


def collect(path, role):
    source = path.read_text(encoding="utf-8", errors="replace")
    ids = re.findall(r"^(?:test [^\r\n]* \.\.\. )?DEVICE ([0-9a-f]{4}:[0-9a-f]{4}) host_nvidia=(true|false)$", source, re.M)
    if len(ids) != 1 or (ids[0][1] == "true") != ids[0][0].startswith("10de:"):
        raise ValueError("expected one adapter with a matching vendor setting")
    rows = re.findall(r"^FORMAT (\d+) (\d+) (true|false) (\d+) (\d+) (\d+)$", source, re.M)
    fmt = [(int(i), int(b), s == 'true') for i, b, s, *_ in rows]
    if fmt != FORMATS:
        raise ValueError("missing, duplicate or reordered formats")
    examples = re.findall(r"^FIRST_MISMATCH (\d+) (\d+) ([a-f0-9]{8}) ([a-f0-9]{8})$", source, re.M)
    first = {i: (code, actual, expected) for i, code, actual, expected in examples}
    if len(first) != len(examples) or set(first) != {r[0] for r in rows if int(r[4])}:
        raise ValueError("each mismatching format must have one example")
    result = []
    total = 0
    for i, bits, signed, count, bad, dxil in rows:
        if int(count) != 1 << int(bits) or not 0 <= int(bad) <= int(count) or not int(dxil):
            raise ValueError(f"invalid coverage in format {i}")
        example = first.get(i, ("-", "-", "-"))
        if int(bad) and (int(example[0]) >= int(count) or example[1] == example[2]):
            raise ValueError("inconsistent mismatch example")
        total += int(bad)
        result.append((role, ids[0][0], i, bits, signed, count, bad, dxil, *example))
    if re.findall(r"^SUMMARY (\d+) (\d+)$", source, re.M) != [("133632", str(total))]:
        raise ValueError("missing or inconsistent summary")
    success = "test result: ok. 1 passed; 0 failed;" in source
    failure = "test result: FAILED. 0 passed; 1 failed;" in source
    if success != (total == 0) or failure != (total != 0):
        raise ValueError("Rust test status disagrees with mismatch counts")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("role", choices=["parent", "merged", "tip", "merged-control"])
    args = parser.parse_args()
    values = collect(args.capture, args.role)
    print(*HEADER, sep="\t")
    for row in values:
        print(*row, sep="\t")
