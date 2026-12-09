"""Check a real-adapter readback against independent binary64 interval arithmetic."""

import argparse
import struct
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("log", type=Path)
parser.add_argument("mode", choices=("dynamic", "zero"))
parser.add_argument("device", choices=("hardware", "warp"))
args = parser.parse_args()

def value(bits):
    return struct.unpack(">f", bits.to_bytes(4, "big"))[0]

adapter = None
rows = {}
for line in args.log.read_text(encoding="utf-8-sig", errors="replace").splitlines():
    if line.startswith("RAY_ADAPTER\t"):
        _, label, vendor, device, flags, luid = line.split("\t")
        if label == args.device:
            adapter = (vendor, device, int(flags, 16), luid)
    elif line.startswith("RAY_PROBE\t"):
        _, label, case, lo, hi, valid, returned = line.split("\t")
        if case == "bounds_matrix" and label == args.device:
            key = int(lo, 16), int(hi, 16)
            if key in rows:
                raise AssertionError(f"Repeated input {key}")
            rows[key] = int(valid), int(returned, 16)

assert adapter and bool(adapter[2] & 2) == (args.device == "warp"), adapter
assert len(rows) == 484, len(rows)
for (lo, hi), got in rows.items():
    lower = 0 if args.mode == "zero" else lo
    numeric = value(lower)
    clamped = lower if numeric > 0.0 else 0
    valid = numeric == numeric and value(clamped) <= value(hi)
    assert got == (int(valid), clamped), (lo, hi, got, int(valid), clamped)
print(f"{args.mode}: {len(rows)} pairs matched on {args.device} {adapter[0]}:{adapter[1]}, flags={adapter[2]:#x}")
