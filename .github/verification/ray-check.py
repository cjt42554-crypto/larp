"""Check the native WARP readback using Python's binary64 comparison of binary32 values."""

import struct
import sys
from pathlib import Path


def as_float(bits):
    return struct.unpack(">f", bits.to_bytes(4, "big"))[0]


log = Path(sys.argv[1]).read_text(encoding="utf-8-sig")
candidate = sys.argv[2] == "candidate"
software = set()
readbacks = {}
for line in log.splitlines():
    if line.startswith("RAY_ADAPTER\t"):
        _, label, vendor, device, flags, luid = line.split("\t")
        if int(flags, 16) & 2:
            software.add(label)
            print(f"{label} uses software adapter {vendor}:{device}, flags={flags}, LUID={luid}")
    elif line.startswith("RAY_PROBE\t"):
        _, label, case, lo, hi, valid, returned = line.split("\t")
        if case == "bounds_matrix":
            readbacks.setdefault(label, {})[(int(lo, 16), int(hi, 16))] = (
                int(valid), int(returned, 16)
            )

if "warp" not in software:
    raise SystemExit("Missing a DXGI software-flagged WARP observation")
for label in sorted(software):
    rows = readbacks[label]
    if len(rows) != 256:
        raise SystemExit(f"Incomplete {label} matrix: {len(rows)} pairs")
    differences = []
    for (lo, hi), observed in rows.items():
        # Every binary32 boundary in this matrix has an exact binary64 representation.
        clamped = lo if as_float(lo) > 0.0 else 0
        expected = (int(as_float(clamped) <= as_float(hi)), clamped)
        if observed != expected:
            differences.append((lo, hi, observed, expected))
    print(f"{label}: {len(rows)} distinct finite pairs, {len(differences)} different from the reference")
    for lo, hi in ((1, 0), (0, 0x80000001), (1, 1), (2, 1), (0, 0x80000000)):
        valid, lower = rows[(lo, hi)]
        print(f"  {lo:08x}/{hi:08x}: valid={valid}, returned TMin={lower:08x}")
    if candidate and differences:
        raise SystemExit(f"First candidate mismatch: {differences[0]}")
