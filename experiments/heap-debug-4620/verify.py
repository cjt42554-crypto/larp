#!/usr/bin/env python3
"""Verify the archived WARP and physical-device evidence offline."""

import argparse
import csv
import hashlib
import io
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
from summarize import examine_lines


ROOT = Path(__file__).resolve().parent
REVISIONS = {
    "baseline": "fa29b64edab86746ee7b1dbbb99984b42e517077",
    "fixed": "bcfdd6225f319fea79d94911047900a781e06d39",
}
NATIVE_SOURCE = {
    "native/.github/workflows/native-heap-debug-4620.yml": "2e5d93952448ab549e6c2fbddd9a85f2325c266d",
    "native/.github/verification/heap-debug-4620/heap_recovery_fixture.rs": "fd2cd3f65401c96e6f6fcb892187a7a6381bea45",
    "native/.github/verification/heap-debug-4620/prepare.py": "4286e2febb4d8524460655d47a576b0087b5cf6d",
}
RECOVERY = "injected_transient_oom_then_retry"
REUSE = "existing_fit_survives_transient_oom"
HEALTHY = "healthy_placed_buffer_control"
CASES = (RECOVERY, REUSE, HEALTHY)
COUNT_FIELDS = (
    "corruption", "error", "warning", "info", "message", "unknown", "stored",
    "retrievable", "denied", "discarded", "denied_total", "discarded_total",
)
WARP_FILTER = (
    "D3D12_DEBUG_FILTER phase=startup covers_warnings_and_errors=true "
    "allow_severities=[] deny_severities=[D3D12_MESSAGE_SEVERITY(3)] "
    "allow_categories=0 allow_ids=0 deny_categories=0 deny_ids=0"
)
WARP_DETAILS = (
    "DEVICE ", "D3D12_DEBUG_", "HEAP ", "CALL ", "PLACED_", "TEARDOWN ", "test result: ",
)
WARP_DLL = "System D3D12 debug DLL file version 10.0.26100.33648 (WinBuild.160101.0800)"


def table(rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def sections(data, header):
    groups = {}
    for line in data.splitlines():
        if match := header.fullmatch(line):
            key = match.groups()
            assert key not in groups, key
            groups[key] = []
            current = groups[key]
        elif line:
            assert groups, line
            current.append(line)
    return groups


def verify_manifest():
    manifest = ROOT / "SHA256SUMS"
    expected = {}
    for line in manifest.read_text().splitlines():
        digest, name = line.split("  ", 1)
        name = name.removeprefix("./")
        assert name not in expected and re.fullmatch(r"[0-9a-f]{64}", digest), line
        expected[name] = digest
    found = {
        path.relative_to(ROOT).as_posix(): path
        for path in ROOT.rglob("*")
        if path.is_file() and path != manifest and ".git" not in path.relative_to(ROOT).parts
    }
    assert found.keys() == expected.keys(), found.keys() ^ expected.keys()
    for name, path in found.items():
        data = path.read_bytes()
        assert hashlib.sha256(data).hexdigest() == expected[name], name
        assert b"\0" not in data, name
        data.decode("utf-8")
    for name, sha in NATIVE_SOURCE.items():
        data = found[name].read_bytes()
        assert hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() == sha, name


def verify_physical():
    evidence = (ROOT / "evidence.txt").read_text()
    header = re.compile(r"\[(original|marked)/(nvidia|radeon)/(baseline|fixed)/(layer|no-layer-control)/(\w+\.log)\]")
    rows = []
    parts = sections(evidence, header)
    expected = {
        ("original", adapter, variant, "layer", f"{case}.log")
        for adapter in ("radeon", "nvidia")
        for variant in REVISIONS
        for case in (RECOVERY, REUSE)
    }
    for adapter in ("radeon", "nvidia"):
        for variant in REVISIONS:
            expected.add(("marked", adapter, variant, "layer", f"{HEALTHY}.log"))
        expected.add(("marked", adapter, "fixed", "layer", f"{RECOVERY}.log"))
    for case in (RECOVERY, REUSE):
        expected.add(("original", "radeon", "baseline", "no-layer-control", f"{case}.log"))
    assert parts.keys() == expected, parts.keys() ^ expected
    for (dataset, adapter, variant, mode, filename), lines in parts.items():
        row, _ = examine_lines(lines, Path(filename), dataset, adapter, variant, mode)
        active = mode == "layer"
        scenario = row["case"]
        expected_heap = int(variant == "fixed" or scenario != RECOVERY)
        expected_placed = int(scenario == HEALTHY or (scenario == RECOVERY and variant == "fixed"))
        assert row["dxgi_adapter"] == {"nvidia": "10de:2d59", "radeon": "1002:13c0"}[adapter]
        assert row["native_heap"] == row["released"] == expected_heap, row
        assert row["placed_success"] == expected_placed and row["placed_validation"] == 0, row
        assert row["placed_bytes_marker"] == (65536 if dataset == "marked" else 0), row
        assert row["validation_warning"] == row["loader_error"] == 0, row
        if active and adapter == "radeon":
            assert row["startup_vuids"] == "VUID-VkPhysicalDeviceProperties2-pNext-pNext", row
            assert row["fixture_vuids"] == "" and row["validation_error"] == 1, row
            assert any("unknown VkStructureType (1000573001)" in line for line in lines), row
        if active and adapter == "nvidia":
            memory_vuid = "VUID-VkBufferUsageFlags2CreateInfo-usage-parameter"
            assert row["startup_vuids"] == memory_vuid, row
            assert row["fixture_vuids"] == (memory_vuid if expected_heap else ""), row
            assert row["validation_error"] == 1 + expected_heap, row
            if expected_heap:
                create_buffer = next(i for i, line in enumerate(lines) if memory_vuid in line and "vkCreateBuffer():" in line)
                heap_return = next(i for i, line in enumerate(lines) if line.startswith("HEAP ") and "source=driver" in line)
                assert create_buffer < heap_return and "requires the extensions VK_EXT_memory_decompression" in lines[create_buffer]
        if not active:
            assert adapter == "radeon" and variant == "baseline" and row["validation_error"] == 0, row
        rows.append(row)
    assert table(rows) == (ROOT / "observations.tsv").read_text()


def warp_excerpt(log_paths):
    output = []
    for variant, path in zip(REVISIONS, log_paths, strict=True):
        output.append(f"[{variant}]")
        current = None
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = re.sub(r"\x1b\[[0-9;]*m", "", line)
            if timestamp := re.search(r"\d{4}-\d{2}-\d{2}T[\d:.]+Z ", line):
                line = line[timestamp.end():].rstrip()
            if match := re.fullmatch(r"Running heaps::heap_recovery_fixture::(\w+)", line):
                current = match[1]
                output.extend(("", f"[{variant}/{current}]"))
            elif current is None and line.startswith(("Revision ", "System D3D12 debug DLL file version ")):
                output.append(line)
            elif current is not None and (line.startswith(WARP_DETAILS) or " ... D3D12_DEBUG_LAYER enabled" in line):
                output.append(re.sub(r"Addr=0x[0-9a-fA-F]+", "Addr=<address>", line))
        output.append("")
    return "\n".join(output).rstrip("\n") + "\n"


def warp_rows(evidence):
    header = re.compile(r"\[(baseline|fixed)(?:/([\w]+))?\]")
    groups = sections(evidence, header)
    rows = []
    for variant, revision in REVISIONS.items():
        assert groups[variant, None] == [f"Revision {revision}", WARP_DLL], variant
        for case in CASES:
            lines = groups[variant, case]
            expected_heap = int(variant == "fixed" or case != RECOVERY)
            placed_bytes = 65536 if case == HEALTHY or (variant == "fixed" and case == RECOVERY) else 0
            expected_info = 4 * expected_heap + (2 if placed_bytes else 0)
            injected = {RECOVERY: 2, REUSE: 1, HEALTHY: 0}[case]
            assert f"test heaps::heap_recovery_fixture::{case} ... D3D12_DEBUG_LAYER enabled" in lines, lines
            assert "DEVICE 1414:008c software=true" in lines and WARP_FILTER in lines, lines
            assert f"TEARDOWN released={expected_heap} held=0" in lines, lines
            assert len([line for line in lines if line.startswith("test result: ok. 1 passed; 0 failed")]) == 1, lines
            assert sum("source=driver hr=0x00000000 object=true" in line for line in lines) == expected_heap, lines
            assert sum("source=injected " in line for line in lines) == injected, lines
            markers = [line for line in lines if line.startswith("PLACED_")]
            assert markers == ([f"PLACED_BEGIN bytes={placed_bytes}", f"PLACED_END bytes={placed_bytes}"] if placed_bytes else []), lines
            for phase in ("startup", "fixture"):
                prefix = f"D3D12_DEBUG_COUNTS phase={phase} "
                counts = [line.removeprefix(prefix) for line in lines if line.startswith(prefix)]
                assert len(counts) == 1, lines
                key_values = [item.split("=", 1) for item in counts[0].split()]
                actual = {key: int(value) for key, value in key_values}
                assert tuple(actual) == COUNT_FIELDS, actual
                info = expected_info if phase == "fixture" else 0
                denied = 9 if phase == "startup" else 0
                expected = dict.fromkeys(COUNT_FIELDS, 0)
                expected.update(info=info, denied=denied, denied_total=9, stored=info, retrievable=info)
                assert actual == expected, (variant, case, phase, actual)
                messages = [line for line in lines if line.startswith(f"D3D12_DEBUG_MESSAGE phase={phase} ")]
                assert len(messages) == info, messages
                ids = [int(re.search(r" severity=INFO id=(\d+) ", line)[1]) for line in messages]
                assert set(ids) == ({562, 566, 588, 592} if info else set()), ids
                rows.append({
                    "variant": variant, "case": case, "phase": phase, "adapter": "1414:008c",
                    "scenario_native_heaps": expected_heap, "scenario_injected_requests": injected,
                    "scenario_placed_bytes": placed_bytes, "scenario_released_heaps": expected_heap, **actual,
                })
    assert set(groups) == {(variant, case) for variant in REVISIONS for case in (None, *CASES)}, groups.keys()
    return rows


def main():
    if not __debug__:
        raise SystemExit("Run without Python optimization so the evidence checks are active")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--warp-logs", type=Path, nargs=2, metavar=("BASELINE", "FIXED"))
    args = parser.parse_args()
    verify_manifest()
    verify_physical()
    warp = (ROOT / "warp-evidence.txt").read_text()
    if args.warp_logs:
        assert warp_excerpt(args.warp_logs) == warp, "WARP job output differs from the archived excerpts"
    assert table(warp_rows(warp)) == (ROOT / "warp-observations.tsv").read_text()
    print("Verified 16 physical fixture runs, six WARP fixture runs, two WARP phases each, and pinned native source.")


if __name__ == "__main__":
    main()
