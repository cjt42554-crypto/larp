#!/usr/bin/env python3
"""Check the dense windows against earlier append records and stock shaders."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import csv
from hashlib import sha256
from pathlib import Path
import struct
import subprocess


def previous_counts(path):
    data = path.read_bytes()
    assert len(data) % 4 == 0
    words = struct.unpack(f"<{len(data) // 4}I", data)
    count, overflow = words[:2]
    assert overflow == 0 and count <= 4096
    end = 2 + count * 4
    assert not any(words[end:])
    return Counter(tuple(words[i:i + 4]) for i in range(2, end, 4))


def rows_by_case(path):
    counts = defaultdict(Counter)
    with path.open(newline="") as file:
        for row in csv.DictReader(file, delimiter="\t"):
            site = (int(row["program-index"]) << 28) | (int(row["opcode-tag"]) << 26) | int(row["byte-offset"])
            key = site, int(row["width"]), int(row["active"]), int(row["hits"])
            assert key not in counts[row["scenario"]]
            counts[row["scenario"]][key] = int(row["waves"])
    return counts


def audit(old, new, out, dxv, reference=None):
    report = ["width\tscenario\tvisits\thit-waves\tactive-lanes\thit-lanes\tstock-and-off-dxil-sha256\tstock-and-off-bindings-sha256\thistogram-dxil-sha256"]
    for width in (32, 64):
        original_gpu = old / f"diagnostics-{width}-gpu"
        measured_gpu = new / f"emitter-{width}-gpu"
        original_emit = old / f"stock-{width}-emit"
        measured_emit = new / f"emitter-{width}-emit"
        cases = rows_by_case(measured_gpu / "histogram.tsv")
        assert len(cases) == 9
        for case, histogram in cases.items():
            assert histogram == previous_counts(original_gpu / f"{case}.bin"), (width, case)
            off = measured_emit / f"{case}-off.dxil"
            on = measured_emit / f"{case}-on.dxil"
            stock = off.read_bytes()
            bindings = off.with_suffix(".bindings").read_bytes()
            if reference is None:
                assert stock == (original_emit / f"{case}-off.dxil").read_bytes()
                assert bindings == (original_emit / f"{case}-off.bindings").read_bytes()
            assert stock != on.read_bytes()
            if dxv:
                for path in (off, on):
                    result = subprocess.run([dxv, path], check=True, text=True, capture_output=True)
                    assert "Validation succeeded" in result.stdout + result.stderr, path
            counts = sum(histogram.values())
            hit_waves = sum(n for (_, _, _, hits), n in histogram.items() if hits)
            active = sum(lanes * n for (_, _, lanes, _), n in histogram.items())
            hits = sum(lanes * n for (_, _, _, lanes), n in histogram.items())
            report.append("\t".join(map(str, [
                width, case, counts, hit_waves, active, hits, sha256(stock).hexdigest(),
                sha256(bindings).hexdigest(), sha256(on.read_bytes()).hexdigest(),
            ])))
        assert sum(sum(hist.values()) for hist in cases.values()) == 132
        print(f"wave{width}: 132 visits match the original per-wave records.")
    if reference is not None:
        expected = reference.read_text(encoding="utf-8").splitlines()
        if expected[:1] != report[:1] or sorted(expected[1:]) != sorted(report[1:]):
            raise ValueError("The measured counts or shader fingerprints differ from the reference table.")
        print("All 18 measurements and their three SHA-256 digests match the published reference.")
    else:
        print("All 18 stock and probe-off DXIL files and binding descriptions match byte for byte.")
    if dxv:
        print("Microsoft DXV accepted all 18 stock-equivalent and all 18 instrumented shaders.")
    out.write_text("\n".join(report) + "\n")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--dxv", type=Path)
    parser.add_argument("--reference", type=Path, help="compare to the published results TSV in place of stock DXIL files")
    args = parser.parse_args()
    audit(args.old, args.new, args.out, args.dxv, args.reference)
