"""Recalculate recorded MED3 GPU timings and check the captured shader provenance."""

import argparse
import csv
from hashlib import sha256
from io import StringIO
from itertools import product
from pathlib import Path
from statistics import median, quantiles
import struct
import subprocess

from kernels import LANE_CASES, ROOTS, SHAPES, expected


ROOT = Path(__file__).resolve().parent
RUNS = {
    ("radeon", "main"): 0,
    ("radeon", "isa"): 1,
    ("nvidia", "main"): 0,
    ("nvidia", "repeat"): 1,
}
DEVICES = {
    "radeon": ("1002:13c0", 64, 100_000_000),
    "nvidia": ("10de:2d59", 32, 1_000_000_000),
}
REVISIONS = {
    "base": "9e67deae61b30935407fdf248085f8a98af71c78",
    "committed": "fa1f26aed04d583bda40569ad671839b5c8ba22e",
}


def read_tsv(path):
    with path.open(newline="") as source:
        return list(csv.DictReader(source, delimiter="\t"))


def timing_summary():
    table = StringIO()
    writer = csv.writer(table, delimiter="\t", lineterminator="\n")
    writer.writerow(("adapter", "run", "workload", "pairs", "base_median_us", "candidate_median_us",
                     "paired_median_pct", "paired_p10_pct", "paired_p90_pct"))
    observations = {
        (row["adapter"], row["run"], row["workload"]): row
        for row in read_tsv(ROOT / "console-observations.tsv")
    }
    assert len(observations) == 16
    for (device, label), first in RUNS.items():
        for (shape_index, shape), (profile_index, profile) in product(enumerate(SHAPES), enumerate(ROOTS)):
            workload = f"{shape}-{profile}"
            pairs = read_tsv(ROOT / f"timestamps/{device}/{label}/{workload}.tsv")
            observed = observations[device, label, workload]
            pci, width, frequency = DEVICES[device]
            assert observed["pci_id"] == pci and observed["flags"] == "0x0"
            assert observed["host_wave_min"] == "32" and int(observed["host_wave_max"]) == width
            assert int(observed["frequency_hz"]) == frequency and observed["verified_lanes"] == "65536"
            assert observed["vkd3d_proton_build"] == "020fc9441762f67+"
            assert len(pairs) == 48, (device, label, workload)
            baseline, candidate = [], []
            for i, pair in enumerate(pairs):
                assert int(pair["round"]) == i
                assert pair["order"] == ("BA" if (first + shape_index + profile_index + i) % 2 else "AB")
                before, after = int(pair["base_ticks"]), int(pair["patch_ticks"])
                assert before > 0 and after > 0
                baseline.append(before)
                candidate.append(after)
            ratios = [100 * (after / before - 1) for before, after in zip(baseline, candidate, strict=True)]
            deciles = quantiles(ratios, n=10, method="inclusive")
            writer.writerow((device, label, workload, len(pairs), f"{median(baseline) * 1e6 / frequency:.5f}",
                             f"{median(candidate) * 1e6 / frequency:.5f}", f"{median(ratios):.3f}",
                             f"{deciles[0]:.3f}", f"{deciles[-1]:.3f}"))
    return table.getvalue()


def verify_readbacks():
    patterns = {}
    for row in read_tsv(ROOT / "readback-lanes.tsv"):
        shape, profile = row["workload"].rsplit("-", 1)
        role = row["role"]
        pattern = patterns.setdefault((row["workload"], role), bytearray())
        lane = int(row["lane"])
        assert len(pattern) == lane * 16, row
        values = tuple(int(row[f"dword{i}"], 16) for i in range(4))
        assert values == expected(shape, profile, role == "candidate", lane), row
        pattern.extend(struct.pack("<4I", *values))
    assert len(patterns) == 8 and all(len(values) == 16 * LANE_CASES for values in patterns.values())

    keys = set()
    for row in read_tsv(ROOT / "readback-checks.tsv"):
        run = (row["adapter"], row["run"])
        workload, role = row["workload"], row["role"]
        observed = (*run, workload, role)
        assert observed not in keys and run in RUNS
        keys.add(observed)
        lanes = int(row["verified_lanes"])
        assert lanes == 65_536 and int(row["dwords_per_lane"]) == 4
        reconstructed = patterns[workload, role] * (lanes // LANE_CASES)
        assert len(reconstructed) == int(row["bytes"]) == lanes * 16 and sha256(reconstructed).hexdigest() == row["sha256"]
    assert len(keys) == 32
    print(f"{len(keys)} raw readback hashes reconstructed from observed 32-lane patterns")


def verify_shader_signatures(replay=None, dxv=None):
    guest = {(row["shape"], row["guest_wave"], row["mode"]): row for row in read_tsv(ROOT / "guest-signatures.tsv")}
    assert len(guest) == 8
    if replay:
        for (shape, wave, mode), row in guest.items():
            code = (replay / f"guest/{shape}-{wave}-{mode}.gcn").read_bytes()
            assert len(code) == int(row["bytes"]) and sha256(code).hexdigest() == row["sha256"]
        for role, revision in REVISIONS.items():
            assert (replay / role / "revision").read_text().strip() == revision

    emissions = {}
    for row in read_tsv(ROOT / "emissions.tsv"):
        adapter, shape, mode = row["adapter"], row["shape"], row["mode"]
        key = (adapter, shape, mode)
        assert key not in emissions and mode in {"on", "off"} and shape in SHAPES
        assert int(row["guest_wave"]) == DEVICES[adapter][1]
        emissions[key] = row
        for role in ("base", "candidate"):
            assert row[f"{role}_frozen_sha256"] == row[f"{role}_replay_sha256"]
            assert row[f"{role}_frozen_binding_sha256"] == row[f"{role}_replay_binding_sha256"]
            assert row[f"{role}_replay_dxv"] == "pass"
            if replay:
                path = replay / ("base" if role == "base" else "committed") / adapter / f"{shape}-{mode}.dxil"
                actual = path.read_bytes()
                assert len(actual) == int(row[f"{role}_bytes"])
                assert sha256(actual).hexdigest() == row[f"{role}_frozen_sha256"]
                assert sha256(path.with_suffix(".bindings").read_bytes()).hexdigest() == row[f"{role}_frozen_binding_sha256"]
                if dxv:
                    checked = subprocess.run([dxv, path], capture_output=True, text=True, check=True)
                    assert "Validation succeeded." in checked.stdout + checked.stderr
        assert (row["base_frozen_sha256"] == row["candidate_frozen_sha256"]) == (mode == "off")
        assert row["base_frozen_binding_sha256"] == row["candidate_frozen_binding_sha256"]
    assert len(emissions) == 8

    measured = {}
    for row in read_tsv(ROOT / "timed-dumps.tsv"):
        adapter, label, shape, role = (row[name] for name in ("adapter", "run", "shape", "role"))
        assert (adapter, label) in RUNS and role in {"base", "candidate"}
        key = (adapter, label, shape, role)
        assert key not in measured
        measured[key] = row["dxil_sha256"]
        emission = emissions[adapter, shape, "on"]
        assert row["dxil_sha256"] == emission[f"{role}_frozen_sha256"]
        assert row["dxil_bytes"] == emission[f"{role}_bytes"]
    assert len(measured) == 16 and len(set(measured.values())) == 8
    print("8 distinct timed DXIL shaders match exact revisions, plus 8 off controls and all binding signatures")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, help="directory containing exact base/committed emission and guest code")
    parser.add_argument("--dxv", type=Path, help="Microsoft DXV executable for use with --replay")
    args = parser.parse_args()
    if args.dxv and not args.replay:
        parser.error("--dxv requires --replay")
    assert timing_summary() == (ROOT / "summary.tsv").read_text()
    print("768 paired timestamps reproduced (576 main/repeat; 192 RADV diagnostics)")
    verify_readbacks()
    verify_shader_signatures(args.replay, args.dxv.resolve() if args.dxv else None)


if __name__ == "__main__":
    main()
