#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Derive portable tables from a completed replay without exporting its raw records."""

from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import re
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

from compile import HEAPS
from fixture import CASES, build_case
from rounding import identify
from verify import ARMS, read_table, write_table

ADAPTERS = {"nvidia": "10de:2d59", "radeon": "1002:13c0"}


def find_fields(pattern, log):
    matches = re.findall(pattern, log, re.M)
    assert len(matches) == 1, (pattern, matches)
    return matches[0]


def probe_record(path, adapter, heap, narrow_supported):
    log = (path / "run.log").read_text()
    status = int((path / "status").read_text())
    pci = find_fields(r"^ADAPTER ([a-f0-9:]+) flags=0 shader_model=66 binding=3$", log)
    assert pci == ADAPTERS[adapter]
    device, driver = find_fields(r"Found device: (.*) \((NVIDIA [^)]+|radv [^)]+)\)$", log)
    vkd3d = find_fields(r"vkd3d-proton - build: ([^\n]+)$", log)
    descriptor_sizes = find_fields(r"VK_EXT_descriptor_heap enabled \((\d+ / \d+) size,", log)
    conversion = path / "conversion.tsv"
    if status == 0:
        rounding = identify(conversion)
        assert "COMPLETE calibration" in log
        return (adapter, heap, pci, device, driver, vkd3d, descriptor_sizes, rounding, "tested", "-")
    assert status == 1 and heap == HEAPS[1] and narrow_supported, (path, status)
    assert not conversion.exists() and "COMPLETE calibration" not in log
    assert "CreateDescriptorHeap failed (HRESULT 0x80070057)" in log
    return (adapter, heap, pci, device, driver, vkd3d, descriptor_sizes, "-",
            "heap_creation_rejected", "0x80070057")


def verification(build, capture, summary, probe=None):
    cmd = [sys.executable, "-B", build / "verify.py", capture, summary]
    if probe is not None:
        cmd += ["--probe", probe, "--stages", "diagnostic"]
    run = subprocess.run(cmd, check=False)
    assert run.returncode in (0, 2), (capture, run.returncode)
    values = read_table(summary / "readback-summary.tsv")
    assert values and all(row["dxil_receipt_checked"] == "True" for row in values)
    return values, read_table(summary / "timing-summary.tsv"), run.returncode == 2


def joined_table(path, leading_columns, keyed_rows):
    _, first = keyed_rows[0]
    write_table(path, (*leading_columns, *first), ((*key, *row.values()) for key, row in keyed_rows))


def sum_readbacks(rows):
    assert rows
    dispatches = sum(int(row["dispatches"]) for row in rows)
    words = sum(int(row["dispatches"]) * int(row["words_per_dispatch"]) for row in rows)
    failing = sum(int(row["failing_dispatches"]) for row in rows)
    wrong = sum(int(row["total_wrong_words"]) for row in rows)
    return dispatches, words, failing, wrong


def dxil_evidence(build, captures, manifest):
    proof = []
    for row in manifest:
        shader = build / "shaders" / row["heap_size"] / (row["arm"] + ".ll")
        ir = shader.read_text()
        modes = re.findall(r"^\s*call void @dx\.op\.barrier\(i32 80, i32 (\d+)\)", ir, re.M)
        atomics = re.findall(r"^.*atomicrmw umax i32 addrspace\(3\).*seq_cst", ir, re.M)
        assert len(modes) == int(row["static_barrier_sites"]) and set(modes) == {"11"}
        assert len(atomics) == (row["arm"] == "pr")
        proof.append((row["arm"], row["heap_size"], len(modes), modes[0], len(atomics)))

    physical = []
    for adapter, size in captures:
        expected = {row["dxil_sha256"]: row for row in manifest if int(row["heap_size"]) == size}
        dumps = captures[adapter, size] / "values/shader-dumps"
        for dxil in sorted(dumps.glob("*.dxil")):
            file = dxil.read_bytes()
            digest = sha256(file).hexdigest()
            match = expected.pop(digest)
            assert len(file) == int(match["dxil_bytes"])
            spirv = dxil.with_suffix(".spv").read_bytes()
            magic, version, _, bound, schema = struct.unpack_from("<5I", spirv)
            assert magic == 0x07230203 and bound > 0 and schema == 0
            spirv_version = f"{version >> 16}.{(version >> 8) & 0xFF}"
            physical.append((adapter, size, match["arm"], dxil.stem, len(file), digest, len(spirv),
                             sha256(spirv).hexdigest(), spirv_version))
        assert not expected, (adapter, size, expected)
    return proof, physical


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--build", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--repeat-root", type=Path, help="directory containing optional repeat-1, repeat-2, ... captures")
    args = parser.parse_args()
    build = args.build.resolve()
    dest = args.destination
    dest.mkdir(parents=True, exist_ok=True)
    hardware, captures, initial, timing, diagnostic = [], {}, [], [], []
    strict_failure = False
    repeats = {}
    if args.repeat_root:
        for directory in args.repeat_root.iterdir():
            match = re.fullmatch(r"repeat-([1-9]\d*)", directory.name)
            if directory.is_dir() and match:
                repeats[int(match[1])] = directory
        assert sorted(repeats) == list(range(1, len(repeats) + 1)) and repeats

    with TemporaryDirectory() as temporary:
        scratch = Path(temporary)
        for adapter in ADAPTERS:
            for heap in HEAPS:
                profile = args.capture / adapter / str(heap)
                tested = probe_record(profile / "probe", adapter, heap, (adapter, HEAPS[0]) in captures)
                hardware.append(tested)
                if tested[-2] != "tested":
                    assert not any((profile / stage).exists() for stage in ("values", "diagnostic", "forward", "reverse"))
                    continue
                key = (adapter, heap)
                captures[key] = profile
                values, samples, failure = verification(build, profile, scratch)
                strict_failure |= failure
                initial += [(key, row) for row in values]
                timing += [(key, row) for row in samples]
                diagnostic += [((*key, 0), row) for row in values if row["stage"] == "diagnostic"]
                probe = profile / "probe/conversion.tsv"
                for batch, capture in sorted(repeats.items()):
                    rows, _, failure = verification(build, capture / adapter / str(heap), scratch, probe)
                    strict_failure |= failure
                    diagnostic += [((*key, batch), row) for row in rows]

    write_table(dest / "profiles.tsv", ("adapter", "heap_size", "pci_id", "device", "driver", "vkd3d_build",
                                      "reported_descriptor_sizes", "conversion_mode", "status", "hresult"), hardware)
    joined_table(dest / "readback-summary.tsv", ("adapter", "heap_size"), initial)
    joined_table(dest / "timing-summary.tsv", ("adapter", "heap_size"), timing)
    joined_table(dest / "diagnostic-batches.tsv", ("adapter", "heap_size", "batch"), diagnostic)
    clocks = []
    for (adapter, heap), profile in captures.items():
        clock_rows = [row for stage in ("forward", "reverse") for row in read_table(profile / stage / "timing.tsv")]
        assert clock_rows
        frequency = ",".join(str(hz) for hz in sorted({int(row["hz"]) for row in clock_rows}))
        accepted = [row for row in clock_rows if row["valid"] == "1"]
        exceeds_u32 = any(int(row["second_stop"]) > 2**32 - 1 for row in accepted)
        clocks.append((adapter, heap, frequency, exceeds_u32, len(clock_rows), len(accepted)))
    write_table(dest / "gpu-clock-check.tsv", ("adapter", "heap_size", "frequency_hz", "clock_tick_above_u32",
                "recorded_pairs", "valid_pairs"), clocks)
    metrics = ("kind", "groups", "group_offset", "width", "rounds", "operation_slots", "same_slot",
               "earlier_slot", "later_slot", "cross_lane_writes", "cross_round", "cached_seed_words",
               "packed_seed_words", "cache_reads", "backing_reads", "output_writes")
    fixture_rows = []
    for case in CASES:
        _, _, info = build_case(case, "nearest")
        fixture_rows.append((case.name, *(info.get(column, 0) for column in metrics)))
    write_table(dest / "fixtures.tsv", ("fixture", *metrics), fixture_rows)
    totals = []
    for adapter, heap in captures:
        for fixture in ("slot-snapshot-g1", "slot-chain-g1"):
            for arm in ARMS:
                matching = [(batch, row) for (card, size, batch), row in diagnostic if (card, size) == (adapter, heap)
                            and row["fixture"] == fixture and row["arm"] == arm]
                for span, start, stop in (("initial", 0, 1), ("additional", 1, len(repeats) + 1),
                                          ("combined", 0, len(repeats) + 1)):
                    rows = [row for batch, row in matching if start <= batch < stop]
                    if rows:
                        totals.append((adapter, heap, fixture, arm, span, *sum_readbacks(rows)))
    write_table(dest / "diagnostic-totals.tsv", ("adapter", "heap_size", "fixture", "arm", "span",
                 "dispatches", "readback_words", "failing_dispatches", "wrong_words"), totals)
    counts = [("round_safe", *sum_readbacks([row for _, row in initial if row["oracle"] == "rounds"])),
              ("initial_all", *sum_readbacks([row for _, row in initial])),
              ("diagnostic_combined", *sum_readbacks([row for _, row in diagnostic]))]
    if repeats:
        extra = [row for (_, _, batch), row in diagnostic if batch > 0]
        counts += [("additional_diagnostic", *sum_readbacks(extra)),
                   ("all_combined", *sum_readbacks([row for _, row in initial] + extra))]
    write_table(dest / "readback-totals.tsv", ("scope", "dispatches", "readback_words",
                 "failing_dispatches", "wrong_words"), counts)

    manifest = read_table(build / "shaders/manifest.tsv")
    write_table(dest / "dxil.tsv", tuple(manifest[0]), (row.values() for row in manifest))
    proof, physical = dxil_evidence(build, captures, manifest)
    write_table(dest / "dxil-ir.tsv", ("arm", "heap_size", "static_barrier_calls", "barrier_mode",
                                       "groupshared_atomic_umax_seq_cst_sites"), proof)
    write_table(dest / "physical-submissions.tsv", ("adapter", "heap_size", "arm", "vkd3d_hash", "dxil_bytes",
                "dxil_sha256", "spirv_bytes", "spirv_sha256", "spirv_version"), physical)
    (dest / "dxc-version.txt").write_text((build / "shaders/dxc-version.txt").read_text())
    return 2 if strict_failure else 0


if __name__ == "__main__":
    raise SystemExit(main())
