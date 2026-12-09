#!/usr/bin/env python3
"""Extract layer presence, diagnostics, and allocation evidence from fixture logs."""

import argparse
import csv
from pathlib import Path
import re


CASES = {
    "existing_fit_survives_transient_oom",
    "healthy_placed_buffer_control",
    "injected_transient_oom_then_retry",
}
VULKAN = re.compile(
    r"(?:^Validation (Information|Warning|Error):)"
    r"|(?::(info|warn|err):vkd3d-proton:vkd3d_debug_messenger_callback:)"
)
LOADER = re.compile(r"^\[Vulkan Loader\] (INFO|WARNING|ERROR) \|")
OPENXR_WARNING = re.compile(r"^warn:\s+OpenXR:")
VUID = re.compile(r"\bVUID-[\w-]+")
SEVERITY = {
    "Information": "info",
    "Warning": "warning",
    "Error": "error",
    "info": "info",
    "warn": "warning",
    "err": "error",
}
PLACED = re.compile(r"^PLACED_END bytes=(\d+)$")
INTERESTING = re.compile(
    r"^(?:DEVICE |HEAP |CALL |PLACED_|TEARDOWN |test result:|info:\s+Found device:)"
    r"|Validation layers (?:seem|do not seem) to be loaded correctly"
    r'|(?:Insert instance|Inserted device) layer "VK_LAYER_KHRONOS_validation"'
    r"|vkd3d-proton - build:"
)


def examine(path, dataset, adapter, variant, mode):
    return examine_lines(path.read_text().splitlines(), path, dataset, adapter, variant, mode)


def examine_lines(observations, path, dataset, adapter, variant, mode):
    row = {
        "dataset": dataset,
        "adapter": adapter,
        "variant": variant,
        "layer_mode": mode,
        "case": path.stem,
        "dxgi_adapter": "",
        "instance_layer": 0,
        "device_layer": 0,
        "debug_sentinel": "",
        "loader_warning": 0,
        "loader_error": 0,
        "openxr_warning": 0,
        "validation_info": 0,
        "validation_warning": 0,
        "validation_error": 0,
        "placed_validation": 0,
        "startup_vuids": [],
        "fixture_vuids": [],
        "placed_vuids": [],
        "injected": 0,
        "native_heap": 0,
        "placed_bytes_marker": 0,
        "placed_success": 0,
        "released": 0,
        "passed": 0,
    }
    excerpts = []
    phase = "startup"
    for index, line in enumerate(observations):
        loader = LOADER.search(line)
        validator = VULKAN.search(line)
        openxr = OPENXR_WARNING.search(line)
        keep = bool(INTERESTING.search(line) or validator or openxr)
        if loader and loader[1] in ("WARNING", "ERROR"):
            row[f"loader_{loader[1].lower()}"] += 1
            keep = True
        if openxr:
            row["openxr_warning"] += 1
        if validator:
            row[f"validation_{SEVERITY[validator[1] or validator[2]]}"] += 1
            if phase == "placed":
                row["placed_validation"] += 1
            if match := VUID.search(line):
                row[f"{phase}_vuids"].append(match[0])
        if line.startswith("DEVICE "):
            assert line.endswith("software=false"), path
            row["dxgi_adapter"] = line.split()[1]
            phase = "fixture"
        if 'Insert instance layer "VK_LAYER_KHRONOS_validation"' in line:
            row["instance_layer"] = 1
        if 'Inserted device layer "VK_LAYER_KHRONOS_validation"' in line:
            row["device_layer"] = 1
        if "Validation layers seem to be loaded correctly" in line:
            row["debug_sentinel"] = "present"
        if "Validation layers do not seem to be loaded correctly" in line:
            row["debug_sentinel"] = "absent"
        if line.startswith("HEAP "):
            if "source=driver" in line:
                assert "hr=0x00000000 object=true" in line, path
                assert "bytes=134217728" in line, path
                row["native_heap"] += 1
            elif "source=injected" in line:
                row["injected"] += 1
        if line.startswith("PLACED_BEGIN "):
            phase = "placed"
        if match := PLACED.match(line):
            assert phase == "placed", path
            row["placed_bytes_marker"] = int(match[1])
            phase = "fixture"
        if line.startswith("CALL real_placed_buffer ") and "present=true" in line:
            row["placed_success"] = 1
        if match := re.fullmatch(r"TEARDOWN released=(\d+) held=0", line):
            row["released"] = int(match[1])
        if line.startswith("test result: ok. 1 passed; 0 failed"):
            row["passed"] = 1
        if keep:
            excerpts.append(line)
        if line.startswith("Validation Error:"):
            # Direct-layer output carries the API and pNext description on the next lines.
            for description in observations[index + 1 : index + 3]:
                if description.startswith(("vk", "pNext ->")):
                    excerpts.append(description)

    assert row["passed"] and phase == "fixture", path
    assert row["native_heap"] <= 1 and row["native_heap"] == row["released"], path
    if mode == "layer":
        assert row["instance_layer"] and row["device_layer"], path
        assert row["debug_sentinel"] == "present", path
    else:
        assert not row["instance_layer"] and not row["device_layer"], path
        assert row["debug_sentinel"] == "absent", path
    for key in ("startup_vuids", "fixture_vuids", "placed_vuids"):
        row[key] = ",".join(row[key])
    return row, excerpts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("marked", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--redact-root", type=Path)
    parser.add_argument("--redact-home", type=Path)
    args = parser.parse_args()
    rows, excerpts = [], []
    redactions = []
    for path, replacement in ((args.redact_root, "<scratch-root>"), (args.redact_home, "<home>")):
        if path:
            root = str(path.resolve())
            redactions.extend([(root, replacement), ("Z:" + root.replace("/", "\\"), replacement)])
    for dataset, root in (("original", args.original), ("marked", args.marked)):
        for path in sorted(root.glob("*/*/*/*.log")):
            if path.stem not in CASES:
                continue
            adapter, variant, mode, name = path.relative_to(root).parts
            row, evidence = examine(path, dataset, adapter, variant, mode)
            rows.append(row)
            excerpts.extend([f"[{dataset}/{adapter}/{variant}/{mode}/{name}]", *evidence, ""])
    if not rows:
        raise SystemExit("No fixture logs found")
    report = "\n".join(excerpts)
    for absolute, replacement in redactions:
        report = report.replace(absolute, replacement)
    with (args.output / "observations.tsv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (args.output / "evidence.txt").write_text(report.rstrip("\n") + "\n")


if __name__ == "__main__":
    main()
