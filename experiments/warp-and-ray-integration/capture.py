#!/usr/bin/env python3
"""Extract only test facts and raw synthetic readbacks from local replay captures."""

import argparse
import csv
import hashlib
from pathlib import Path
import re

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("capture", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
roles = ("main", "warp", "ray", "combined")
drivers = ("radeon", "nvidia")

def table(name, columns, rows):
    with (args.output / name).open("w", newline="") as file:
        writer = csv.writer(file, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)

def read(name):
    return (args.capture / name).read_text(encoding="utf-8-sig", errors="replace")

def one(pattern, text):
    values = set(re.findall(pattern, text, flags=re.MULTILINE))
    assert len(values) == 1, (pattern, values)
    return values.pop()

def test_counts(text):
    return one(r"^test result: (?:ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored;", text)

source = []
for role in (*roles, "matrix-main", "matrix-combined"):
    rust = read(f"toolchain-{role}.log")
    version = one(r"^rustc (.+)$", rust)
    host = one(r"^host: (.+)$", rust)
    llvm = one(r"^LLVM version: (.+)$", rust)
    digest = read(f"exe-{role}.sha256").split()[0]
    source.append((role, version, host, "x86_64-pc-windows-gnu", llvm, digest))
table("compilers.tsv", ["role", "rustc", "compiler_host", "target", "llvm", "test_executable_sha256"], source)

suites, readbacks, ray_runs, warp_runs = [], [], [], []
for driver in drivers:
    for role in roles:
        log = read(f"lib-{role}-{driver}.log")
        passed, failed, ignored = test_counts(log)
        tail = log.rsplit("failures:\n", 1)[-1].split("\ntest result:", 1)[0] if int(failed) else ""
        failures = re.findall(r"^    (\w+(?:::\w+)+)$", tail, flags=re.MULTILINE)
        assert len(failures) == int(failed), (role, driver, failures)
        suites.append((role, driver, passed, failed, ignored, ",".join(failures)))

    guard = read(f"warp-test-{driver}.log")
    assert test_counts(guard) == ("1", "0", "0")
    alias = one(r"^warn:  (DxgiFactory::EnumWarpAdapter: .+)$", guard)
    raw_vendor, raw_device, flags = one(
        r"WARP unavailable: DXGI returned ([0-9a-f]{4}):([0-9a-f]{4}) with adapter flags (0x[0-9a-f]+)",
        read(f"lib-combined-{driver}.log"),
    )
    warp_runs.append((driver, f"{raw_vendor}:{raw_device}", flags, alias, "rejected", 1))

    for role in ("main", "combined"):
        for mode in ("dynamic", "zero"):
            tag = f"matrix-{role}-{driver}-{mode}"
            log = read(tag + ".log")
            vendor, pci, flags = one(
                r"^RAY_ADAPTER\thardware\t([0-9a-f]+)\t([0-9a-f]+)\t([0-9a-f]+)\t[0-9a-f:]+$",
                log,
            )
            device_name = one(r"^info:  Found device: (.+)$", log)
            pci_id = f"{vendor}:{pci}"
            records = re.findall(r"^RAY_PROBE\thardware\t([^\r\n]+)$", log, flags=re.MULTILINE)
            assert records
            for record in records:
                case, lo, hi, valid, returned = record.split("\t")
                readbacks.append((role, pci_id, mode, case, lo, hi, valid, returned))

            dxvk = one(r"^info:  DXVK: (.+)$", log)
            vkd3d = one(r"vkd3d-proton - build: (.+)$", log)
            exit_code = int(read(tag + ".status").strip())
            assert "validation succeeded" in read(tag + ".dxv.log").lower()
            dxil = (args.capture / (tag + ".dxil")).read_bytes()
            assert dxil.startswith(b"DXBC")
            ray_runs.append((role, driver, mode, pci_id, flags, device_name, dxvk, vkd3d, exit_code,
                             len(records), hashlib.sha256(dxil).hexdigest(), "accepted"))

table("suite-summary.tsv", ["tree", "adapter", "passed", "failed", "ignored", "failure_tests"], suites)
table("warp-selection.tsv", ["adapter", "pci_id", "observed_flags", "dxvk_enumeration", "selection", "test_passed"], warp_runs)
table("ray-runs.tsv", ["role", "adapter", "tmin_mode", "pci_id", "adapter_flags", "reported_device",
                       "dxvk", "vkd3d_build", "test_exit", "readback_count", "dxil_sha256", "dxv"], ray_runs)
table("readbacks.tsv", ["role", "pci_id", "tmin_mode", "case", "input_tmin_bits", "input_tmax_bits",
                        "gpu_valid", "gpu_tmin_bits"], readbacks)
