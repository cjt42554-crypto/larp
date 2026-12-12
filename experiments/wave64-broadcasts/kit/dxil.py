#!/usr/bin/env python3
"""Validate and count DXIL operations once per byte-identical container."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import csv, os, re, subprocess as sp, sys


def scan(item):
    key, path = item
    cmd = lambda v, a: sp.run(
        [os.environ[v], *a, str(path)], capture_output=True, text=True, timeout=45
    )
    r = cmd("DXV", [])
    if r.returncode or "Validation succeeded." not in r.stdout + r.stderr:
        raise RuntimeError((path.name, r.returncode, (r.stdout + r.stderr)[:230]))
    text = cmd("DXC", ["-dumpbin"])
    assert text.returncode == 0 and "define void @" in text.stdout, path
    ll = text.stdout
    modes = [int(m) for m in re.findall(r"call void @dx\.op\.barrier\(i32 80, i32 (\d+)\)", ll)]
    assert ll.count("call void @dx.op.barrier(") == len(modes)
    calls = re.findall(r"call [^\n]*?@dx\.op\.([A-Za-z0-9]+)", ll)
    count = lambda k: calls.count(k)
    assert key == sha256(path.read_bytes()).hexdigest()
    return [
        key,
        path.stat().st_size,
        len(modes),
        modes.count(9),
        modes.count(13),
        count("waveReadLaneFirst"),
        count("waveActiveBallot"),
        count("waveGetLaneIndex"),
        count("flattenedThreadIdInGroup"),
        count("rawBufferLoad"),
        count("rawBufferStore"),
        len(re.findall(r"\batomicrmw\b", ll)),
        len(re.findall(r"^  (?:%\d+ = |call )", ll, re.M)),
    ]


def validate(dest, dirs):
    unique = {}
    for d in dirs:
        paths = sorted(d.glob("*.dxil"))
        assert paths, d
        for f in paths:
            key = sha256(f.read_bytes()).hexdigest()
            other = unique.setdefault(key, f)
            if other != f:
                assert f.read_bytes() == other.read_bytes()
    with ThreadPoolExecutor(max_workers=3) as pool, dest.open("x") as out:
        table = csv.writer(out, delimiter="\t", lineterminator="\n")
        table.writerow(
            "sha256 bytes barriers shared_only group_uav wave_first ballot lane_index flat raw_loads raw_stores atomics ir_lines".split()
        )
        for row in pool.map(scan, sorted(unique.items())):
            table.writerow(row)
    print("Validated and disassembled", len(unique), "distinct containers")


if __name__ == "__main__":
    validate(Path(sys.argv[1]), [Path(x) for x in sys.argv[2:]])
