#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the shader identities and GPU readbacks, and reduce paired timestamps."""
import argparse
import csv
import hashlib
import re
import statistics
import struct
import subprocess
from collections import Counter
from pathlib import Path

from prepare import CLASSES, HEAD, LANE_CASES, OPERATIONS, STEPS, THREADS

HERE = Path(__file__).resolve().parent
PROFILES = (
    ("nvidia", 32, 32, "10de:2d59", "620.73.4"),
    ("nvidia", 64, 32, "10de:2d59", "620.73.4"),
    ("radeon", 32, 32, "1002:13c0", "26.2.4"),
    ("radeon", 64, 64, "1002:13c0", "26.2.4"),
)
SETTINGS = ("off", "on")
GROUPS = (256, 4096)
PAIRS_PER_PASS = 64
CONVERSIONS_PER_LANE = 2 * STEPS
DXIL_RT_OP = re.compile(r"= call i32 @dx\.op\.legacyF32ToF16\(")


def table(path):
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def write_table(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, rows[0].keys(), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_shader(path):
    data = path.read_bytes()
    assert data[:4] == b"DXBC", path
    return data


def describe_shaders(emit, audit, gpu, guest, host, spirv_dis):
    dumps = {sha(p.read_bytes()): p for p in audit.glob("shader-dumps/*.dxil")}
    assert len(dumps) == (8 if gpu == "nvidia" else 4), (gpu, guest, dumps)
    log = (audit / "device.log").read_text(errors="replace")
    records = []
    for op in OPERATIONS:
        for kind in ("timing", "audit"):
            for setting in SETTINGS:
                stem = emit / setting / f"{op}-{kind}"
                data = read_shader(stem.with_suffix(".dxil"))
                disassembly = stem.with_suffix(".dxil.txt").read_text()
                assert re.search(rf";\s*WaveSize={host}\s*$", disassembly, re.M), stem
                assert f"NumThreads=({THREADS},1,1)" in disassembly, stem
                assert "validation succeeded" in stem.with_suffix(".dxv.log").read_text().lower(), stem
                dxil_ops = len(DXIL_RT_OP.findall(disassembly))
                native_on = gpu == "nvidia" and setting == "on"
                assert dxil_ops == (CONVERSIONS_PER_LANE if native_on else 0), stem
                dxil_sha = sha(data)
                runtime = dumps[dxil_sha]
                spv = runtime.with_suffix(".spv")
                spirv = subprocess.check_output([spirv_dis, spv], text=True)
                assert re.search(rf"LocalSize {THREADS} 1 1", spirv), spv
                spv_ops = len(re.findall(r"\bPackHalf2x16\b", spirv))
                assert spv_ops == dxil_ops, stem
                width_evidence = "DXIL WaveSize; adapter 32..=32; physical PSO readback"
                if gpu == "radeon":
                    sections = re.findall(
                        rf"^name: {re.escape(runtime.name)}\n(.*?)(?=^shader:|\Z)", log, re.M | re.S
                    )
                    assert sections, runtime
                    for section in sections:
                        for field in ("api_subgroup_size", "min_subgroup_size", "max_subgroup_size"):
                            assert re.search(rf"^{field}: {host}$", section, re.M), (runtime, field)
                    assert f"workgroup_size: {THREADS}, 1, 1" in sections[0], runtime
                    width_evidence = "RADV API, minimum and maximum compiled subgroup"
                records.append(dict(
                    gpu=gpu, guest_wave=guest, host_wave=host, operation=op, kind=kind,
                    switch=setting, native_active=int(native_on), dxil_legacy_calls=dxil_ops,
                    spirv_pack_half_ops=spv_ops, dxil_sha256=dxil_sha, spirv_sha256=sha(spv.read_bytes()),
                    vkd3d_shader=runtime.stem, width_evidence=width_evidence,
                ))
            assert (records[-1]["dxil_sha256"] != records[-2]["dxil_sha256"]) == (gpu == "nvidia")
    return records


def audit_rows(guest_dir, out, gpu, guest, host):
    rows = table(out / "readbacks.tsv")
    assert len(rows) == 16
    usable = []
    for row in rows:
        assert int(row["lanes"]) == LANE_CASES
        op, name, setting = (row[key] for key in ("operation", "input", "switch"))
        assert name in CLASSES and setting in SETTINGS and op in OPERATIONS
        wrong = int(row["rtz_errors"])
        native_on = gpu == "nvidia" and setting == "on"
        if row["kind"] == "audit":
            actual = (out / f"{op}-{name}-{setting}.bin").read_bytes()
            rtz = (guest_dir / f"{name}-rtz-audit.bin").read_bytes()
            rne = (guest_dir / f"{name}-rne-audit.bin").read_bytes()
            assert len(actual) == LANE_CASES * CONVERSIONS_PER_LANE * 2
            assert actual == (rne if native_on else rtz), row
            mismatches = [
                sum(a != b for (a,), (b,) in zip(struct.iter_unpack("<H", actual), struct.iter_unpack("<H", oracle)))
                for oracle in (rtz, rne)
            ]
            assert mismatches == [wrong, int(row["rne_errors"])], row
            assert wrong == (49152 if native_on and name == "difference" else 0), row
            usable.append(dict(gpu=gpu, guest_wave=guest, host_wave=host, **row, readback_sha256=sha(actual)))
        else:
            assert row["kind"] == "checksum"
            assert wrong == (4096 if native_on and name == "difference" else 0), row
    assert len(usable) == 8
    return usable


def timing_rows(out, num_errors, gpu, guest, host, pci, driver):
    ticks = table(out / "pairs.tsv")
    assert len(ticks) == len(OPERATIONS) * len(GROUPS) * 2 * PAIRS_PER_PASS
    checks = table(out / "readbacks.tsv")
    assert len(checks) == 16
    for row in checks:
        assert row["input"] == "common" and row["kind"] == "checksum"
        assert int(row["checked"]) == 4 * int(row["lanes"])
        assert int(row["rtz_errors"]) == 0 and int(row["rne_errors"]) == 0, row
    results = []
    for op in OPERATIONS:
        for groups in GROUPS:
            batch = [r for r in ticks if r["operation"] == op and int(r["groups"]) == groups]
            assert len(batch) == 2 * PAIRS_PER_PASS
            combos = [(int(r["pass"]), int(r["pair"])) for r in batch]
            assert set(combos) == {(p, i) for p in (0, 1) for i in range(PAIRS_PER_PASS)}
            assert Counter(r["order"] for r in batch) == {"AB": PAIRS_PER_PASS, "BA": PAIRS_PER_PASS}
            assert {int(r["lanes"]) for r in batch} == {groups * THREADS}
            for (start, pair), row in zip(combos, batch):
                assert row["order"] == ("AB" if (start + pair) % 2 == 0 else "BA")
                assert int(row["off_ticks"]) > 0 and int(row["on_ticks"]) > 0
            (hz,) = {int(r["hz"]) for r in batch}
            off = statistics.median(int(r["off_ticks"]) for r in batch) * 1_000_000 / hz
            on = statistics.median(int(r["on_ticks"]) for r in batch) * 1_000_000 / hz
            ratios = [(int(r["on_ticks"]) / int(r["off_ticks"]) - 1) * 100 for r in batch]
            q1, _, q3 = statistics.quantiles(ratios, method="inclusive")
            count = groups * THREADS * CONVERSIONS_PER_LANE
            stratum = lambda field, value: statistics.median(v for v, r in zip(ratios, batch) if r[field] == value)
            results.append(dict(
                gpu=gpu, pci=pci, driver=driver, guest_wave=guest, host_wave=host, operation=op,
                threads_per_group=THREADS, groups=groups, lanes=groups * THREADS, conversions=count,
                conversion_pairs_per_lane=STEPS, pairs=len(batch), timestamp_hz=hz,
                off_us=f"{off:.3f}", on_us=f"{on:.3f}",
                off_gconv_s=f"{count / (off * 1000):.3f}", on_gconv_s=f"{count / (on * 1000):.3f}",
                paired_time_percent=f"{statistics.median(ratios):+.2f}", q1_percent=f"{q1:+.2f}",
                q3_percent=f"{q3:+.2f}", ab_percent=f"{stratum('order', 'AB'):+.2f}",
                ba_percent=f"{stratum('order', 'BA'):+.2f}", pass0_percent=f"{stratum('pass', '0'):+.2f}",
                pass1_percent=f"{stratum('pass', '1'):+.2f}",
                timed_checkword_errors_off=0, timed_checkword_errors_on=0,
                common_conversion_errors_off=num_errors[op, "common", "off"],
                common_conversion_errors_on=num_errors[op, "common", "on"],
                difference_conversion_errors_off=num_errors[op, "difference", "off"],
                difference_conversion_errors_on=num_errors[op, "difference", "on"],
                audited_conversions_per_case=LANE_CASES * CONVERSIONS_PER_LANE,
            ))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--profile", action="append", choices=[f"{g}-{n}" for g, n, *_ in PROFILES])
    parser.add_argument("--spirv-dis", default="spirv-dis")
    args = parser.parse_args()
    work = args.work_dir.resolve()
    shaders, audits, timing, device = [], [], [], []
    for gpu, guest, host, pci, driver in PROFILES:
        if args.profile and f"{gpu}-{guest}" not in args.profile:
            continue
        emit = work / "emit" / gpu / str(guest)
        path = work / "capture" / gpu / str(guest)
        for phase in ("audit", "time"):
            log = (path / phase / "device.log").read_text(errors="replace")
            available = 32 if gpu == "nvidia" else 64
            assert f"DEVICE {pci} flags=0x0 available=32..={available}" in log
            assert driver in log and "020fc9441762f67+" in log
            assert "test result: ok. 1 passed;" in log
        for setting in SETTINGS:
            log = (emit / setting / "device.log").read_text(errors="replace")
            expected = gpu == "nvidia" and setting == "on"
            request = "1" if setting == "on" else "unset"
            assert f"EMIT guest={guest} request={request}" in log
            assert f"native_rtz={str(expected).lower()}" in log
        shaders.extend(describe_shaders(emit, path / "audit", gpu, guest, host, args.spirv_dis))
        converted = audit_rows(work / "guest", path / "audit", gpu, guest, host)
        audits.extend(converted)
        errors = {(r["operation"], r["input"], r["switch"]): int(r["rtz_errors"]) for r in converted}
        timing.extend(timing_rows(path / "time", errors, gpu, guest, host, pci, driver))
        device.append(dict(
            gpu=gpu, pci=pci, software_flag=0, driver=driver, d3d_min_wave=32, d3d_max_wave=available,
            guest_wave=guest, validated_host_wave=host, vkd3d_build="020fc9441762f67+",
            runtime="Linux GE-Proton11-16", pr_head=HEAD,
        ))
    for name, rows in (("shaders", shaders), ("correctness", audits), ("summary", timing), ("devices", device)):
        write_table(work / f"{name}.tsv", rows)
    print(f"Verified {len(device)} physical profiles, {len(shaders)} shader identities, "
          f"{len(audits)} direct readbacks and {len(timing) * 128} timed pairs")


if __name__ == "__main__":
    main()
