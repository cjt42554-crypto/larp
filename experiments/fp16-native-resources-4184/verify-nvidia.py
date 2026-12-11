#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Select the NVIDIA driver executable-statistics row for each captured shader."""

import argparse
import csv
from hashlib import sha256
from pathlib import Path
import sys

from verify import expect, unique_line


ROOT = Path(__file__).resolve().parent
LEGACY = "580.178.4"
CURRENT = "620.73.4"
API_VERSIONS = {LEGACY: "1.4.312", CURRENT: "1.4.357"}
STAT_FIELDS = ("Pipeline type", "Pipeline hash", "Executable name", "Subgroup size", "Register Count",
               "Binary Size", "Stack Size", "Local Memory Size", "Shared Memory Size")


def capture_entry(capture, replay_folder, capture_driver, replay_driver, source, output):
    folder = capture / source["role"]
    shader = source["vkd3d_shader"]
    for name, field in ((f"{shader}.dxil", "dxil_sha256"), (f"{shader}.spv", "spirv_sha256"),
                        ("f8ec4909d75337c9.rs", "root_signature_sha256")):
        expect(sha256((folder / "dump" / name).read_bytes()).hexdigest() == source[field], f"Unexpected shader digest: {name}")
    log = (folder / "compile.log").read_text()
    expect(f"Found device: NVIDIA GeForce RTX 5060 Laptop GPU (NVIDIA {capture_driver})" in log,
           f"Expected NVIDIA capture driver {capture_driver}")
    expect("ADAPTER 10de:2d59 FLAGS 0x0" in log and "020fc9441762f67+" in log, "Unexpected D3D12 device or runtime")
    expect(unique_line(log, r"^PSO_READY (\d+) DXIL bytes$") == source["dxil_bytes"], "Unexpected DXIL length")
    replay_folder = replay_folder / source["role"]
    replay = (replay_folder / "replay.log").read_text()
    for expected in ("vendorID: 0x10de", "deviceID: 0x2d59", "VK_KHR_pipeline_executable_properties",
                     f"apiVersion: {API_VERSIONS[replay_driver]}"):
        expect(expected in replay, f"Missing native replay device field: {expected}")
    modules = []
    for file in (folder / "archive-spirv").glob("*.comp.spv"):
        if sha256(file.read_bytes()).hexdigest() == source["spirv_sha256"]:
            modules.append(file)
    expect(len(modules) == 1, f"Expected exactly one archive pipeline containing {shader}")
    module, _, pipeline, _, _ = modules[0].name.split(".")
    expect((module, pipeline) == (source["fossilize_module"], source["fossilize_pipeline"]),
           f"Unexpected archive module/PSO identities for {shader}")
    with (replay_folder / "pipeline-stats.csv").open(newline="") as stream:
        matches = [row for row in csv.DictReader(stream) if row["Pipeline hash"] == pipeline]
    expect(len(matches) == 1, f"Expected one executable statistics row for {pipeline}")
    row = {key: matches[0][key] for key in STAT_FIELDS}
    with (output / f"{source['role']}.tsv").open("w", newline="") as fh:
        writer = csv.DictWriter(fh, STAT_FIELDS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerow(row)
    return row


def result_entry(row, source):
    role = source["role"]
    shape, variant = role.split("-", 1)
    expect(row["Pipeline type"] == "COMPUTE" and row["Executable name"] == "CS", f"Unexpected executable kind for {role}")
    expect(row["Pipeline hash"] == source["fossilize_pipeline"], f"Unexpected PSO for {role}")
    expect(row["Subgroup size"] == "32", f"Unexpected subgroup width for {role}")
    return {
        "shape": shape, "variant": variant, "pipeline": row["Pipeline hash"],
        "host_wave_width": int(row["Subgroup size"]), "register_count": int(row["Register Count"]),
        "native_binary_size": int(row["Binary Size"]), "shared_memory_size": int(row["Shared Memory Size"]),
        "stack_size_raw": int(row["Stack Size"]), "local_memory_size_raw": int(row["Local Memory Size"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--driver", choices=API_VERSIONS, default=LEGACY,
                        help="Driver used when VKD3D compiled and captured the archive")
    parser.add_argument("--replay-driver", choices=API_VERSIONS,
                        help="Driver used when Fossilize replayed the archive. Defaults to --driver.")
    parser.add_argument("--replay", type=Path,
                        help="Folder with per-role native replay logs and CSVs, if replayed separately")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    replay_driver = args.replay_driver or args.driver
    if bool(args.capture) != bool(args.out):
        parser.error("pass --capture and --out together")
    if args.replay and not args.capture:
        parser.error("--replay requires --capture")
    if args.capture and args.driver != replay_driver and not args.replay:
        parser.error("a separate-driver capture requires --replay")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
    suffix = "" if args.driver == LEGACY else f"-{args.driver}"
    archive = ROOT / f"nvidia{suffix}-identities.tsv"
    report = f"nvidia{suffix}" if args.driver == replay_driver else f"nvidia-{args.driver}-on-{replay_driver}"
    rows = []
    try:
        with archive.open(newline="") as sources:
            for source in csv.DictReader(sources, delimiter="\t"):
                if args.capture:
                    row = capture_entry(args.capture, args.replay or args.capture, args.driver, replay_driver,
                                        source, args.out)
                else:
                    with (ROOT / "stats" / report / f"{source['role']}.tsv").open(newline="") as stream:
                        row, = list(csv.DictReader(stream, delimiter="\t"))
                rows.append(result_entry(row, source))
        expect(len(rows) == 4, "Expected four selected NVIDIA executable records")
    except (ValueError, OSError, KeyError) as error:
        sys.exit(str(error))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main()
