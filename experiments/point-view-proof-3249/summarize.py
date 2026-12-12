#!/usr/bin/env python3
"""Check the #3249 point-view capture and regenerate its evidence tables."""

import argparse
import csv
import hashlib
import math
import re
import struct
from collections import Counter
from itertools import product
from pathlib import Path
from typing import NamedTuple, Optional


CAPTURES = {"original": (0,), "fallback": (0,)}
ADAPTERS = {"radeon": "1002:13c0", "nvidia": "10de:2d59"}
OPCODES = ("lz", "constant", "dynamic")
VIEWS = ((0, 0), (0, 1), (0, 2), (1, 0), (2, 0))
GROUPS = ("center", "outer", "edge")
DENOMINATORS = (1024, 560, 480, 256)
WIDTH = 80
LABEL_STRIDE = 65536
BIAS = 1 / 512
INPUT_COLUMNS = ("opcode", "listed", "loads", "most", "clamp", "group", "u", "result")
CALLS = re.compile(
    r"\bcall [^@\n]+@dx\.op\.(getDimensions|sampleLevel\.f32|textureLoad\.f32)\(([^)]+)\)"
)


class Coordinate(NamedTuple):
    group: str
    value: float
    boundary: Optional[int] = None
    denominator: Optional[int] = None


class Label(NamedTuple):
    mip: int
    x: int


class Shader(NamedTuple):
    operation: str
    lod: str
    dimension_queries: int
    bias_divisions: int
    dxil_sha256: str
    ir_sha256: str
    validation_sha256: str
    dump_stem: str
    spirv_sha256: str


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def binary32(value):
    return struct.unpack(">f", struct.pack(">f", value))[0]


def hex32(value):
    return struct.pack(">f", value).hex()


def coordinates():
    inputs = [Coordinate("center", binary32((x + 0.5) / WIDTH)) for x in range(WIDTH)]
    inputs.extend((Coordinate("outer", -0.125), Coordinate("outer", 1.125)))
    for boundary, denominator in product(range(1, WIDTH), DENOMINATORS):
        offset = binary32(1 / denominator)
        u = binary32(binary32(boundary - offset) / WIDTH)
        inputs.append(Coordinate("edge", u, boundary, denominator))
    indexed = {hex32(coord.value): coord for coord in inputs}
    require(len(indexed) == len(inputs) == 398, "coordinate matrix must contain 398 unique inputs")
    return indexed


def load_route(opcode, loads, variant):
    return variant == "original" and bool(loads) and opcode in ("lz", "constant")


def inspect_shader(directory, opcode, listed, loads, dump_by_sha):
    tag = f"{opcode}-{listed}-{loads}.dxil"
    where = f"{directory.name}/{tag}"
    ir_path = directory / (tag + ".ir")
    validation = directory / (tag + ".validate")
    ir = ir_path.read_text(encoding="utf-8")
    require(
        validation.read_text(encoding="utf-8").strip() == "Validation succeeded.",
        f"{where}: missing success receipt",
    )
    calls = [(op, args.split(", ")) for op, args in CALLS.findall(ir)]
    samples = [(op, args) for op, args in calls if op != "getDimensions"]
    require(len(samples) == 1, f"{where}: expected one texture instruction call")
    op, args = samples[0]
    load = load_route(opcode, loads, directory.parent.name)
    expected_op = "textureLoad.f32" if load else "sampleLevel.f32"
    require(op == expected_op, f"{where}: expected {expected_op}, found {op}")
    if load:
        require(args[2] == "i32 0", f"{where}: TextureLoad must use view-relative mip zero")
    elif opcode == "dynamic":
        lod = re.fullmatch(r"float (%[0-9]+)", args[-1])
        require(lod is not None, f"{where}: SampleLevel LOD must be an SSA value")
        source = re.search(rf"^\s+{lod[1]} = bitcast i32 (%[0-9]+) to float$", ir, re.M)
        require(source is not None, f"{where}: SampleLevel LOD must come from an input bitcast")
        require(
            re.search(rf"^\s+{source[1]} = extractvalue %dx.types.CBufRet.i32 %[0-9]+, 2$", ir, re.M)
            is not None,
            f"{where}: must read input component 2 for LOD",
        )
    else:
        require(args[-1] == "float 0.000000e+00", f"{where}: SampleLevel must use a literal zero LOD")

    dims = [args for op, args in calls if op == "getDimensions"]
    count = (1 if opcode == "lz" else 2) if listed else int(load)
    require(len(dims) == count, f"{where}: expected {count} GetDimensions calls")
    if dims:
        require(dims[0][-1] == "i32 0", f"{where}: first dimensions query must use mip zero")
    bias_divisions = len(re.findall(r"\bfdiv float 1\.953125e-03,", ir))
    require(bias_divisions == 2 * listed, f"{where}: unexpected coordinate bias")

    digest = sha256(directory / tag)
    require(digest in dump_by_sha, f"{where}: named DXIL absent from runtime dumps")
    dump_stem, spirv_sha = dump_by_sha[digest]
    return Shader(
        "TextureLoad" if load else "SampleLevel",
        "input[2]" if opcode == "dynamic" else "0",
        len(dims),
        bias_divisions,
        digest,
        sha256(ir_path),
        sha256(validation),
        dump_stem,
        spirv_sha,
    )


def inspect_run(directory, adapter, row_count):
    log = (directory / "run.log").read_text(encoding="utf-8", errors="replace")
    require(
        re.findall(r"(?m)^adapter=([0-9a-f:]+)$", log) == [adapter],
        f"{directory.name}: unexpected adapter receipt",
    )
    require(
        re.findall(r"(?m)^POINT_LEVELS complete=(\d+)$", log) == [str(row_count)],
        f"{directory.name}: wrong completion row count",
    )
    require(
        re.search(r"(?m)^test result: ok\. 1 passed; 0 failed;", log),
        f"{directory.name}: missing successful test receipt",
    )
    build = re.findall(r"vkd3d-proton - build: ([0-9a-f]+)", log)
    require(len(build) == 1, f"{directory.name}: missing VKD3D-Proton version receipt")
    logged = set(re.findall(r"Dumping blob to [^\n]*[/\\]([0-9a-f]{16}\.(?:dxil|spv))\.", log))
    receipt = {}
    for path in sorted((directory / "dump").glob("*.dxil")):
        spirv = path.with_suffix(".spv")
        require(
            path.name in logged and spirv.name in logged,
            f"{directory.name}: unlogged shader dump {path.stem}",
        )
        digest = sha256(path)
        require(digest not in receipt, f"{directory.name}: ambiguous runtime DXIL match")
        receipt[digest] = (path.stem, sha256(spirv))
    return build[0], receipt


def clamped_x(value, width):
    return max(0, min(width - 1, math.floor(value)))


def decode(row, coord, case, context, capture):
    raw = row["result"]
    require(re.fullmatch(r"[0-9a-f]{8}", raw) is not None, f"{context}: invalid result bits")
    value = struct.unpack(">f", bytes.fromhex(raw))[0]
    op, listed, loads, most, clamp = case
    load = load_route(op, loads, capture)
    if load and clamp:
        require(raw == "00000000", f"{context}: expected a zero from clamped mip-zero load")
        return None
    expected_mip = most or clamp
    width = WIDTH >> expected_mip
    require(math.isfinite(value) and value == math.trunc(value), f"{context}: noninteger label")
    tag, x = divmod(int(value), LABEL_STRIDE)
    require(tag == expected_mip + 1 and 0 <= x < width, f"{context}: incorrect mip or x in {raw}")
    if load:
        u = binary32(coord.value + binary32(BIAS / width)) if listed else coord.value
        expected_x = clamped_x(binary32(u * width), width)
        require(x == expected_x, f"{context}: TextureLoad x={x}, expected x={expected_x}")
    else:
        lower = clamped_x(coord.value * width, width)
        right_allowed = coord.boundary is not None and coord.boundary % (1 << expected_mip) == 0
        require(
            x == lower or (right_allowed and x == lower + 1),
            f"{context}: SampleLevel x={x} outside adjacent labels",
        )
    return Label(expected_mip, x)


def read_values(path, capture, device, cases, inputs):
    buckets = {case: {} for case in cases}
    with path.open(encoding="ascii", newline="") as file:
        reader = csv.DictReader(file, delimiter="\t")
        require(
            tuple(reader.fieldnames or ()) == INPUT_COLUMNS, f"{capture}/{device}: wrong TSV header"
        )
        for line, row in enumerate(reader, 2):
            where = f"{capture}/{device}/values.tsv line {line}"
            require(None not in row and None not in row.values(), f"{where}: missing or extra fields")
            case = (row["opcode"], *(int(row[key]) for key in ("listed", "loads", "most", "clamp")))
            coord = inputs.get(row["u"])
            require(case in buckets and coord is not None, f"{where}: unknown case or coordinate")
            bucket = buckets[case]
            require(
                row["u"] not in bucket and row["group"] == coord.group,
                f"{where}: duplicate or incorrectly grouped coordinate",
            )
            bucket[row["u"]] = decode(row, coord, case, where, capture)
    for case, results in buckets.items():
        require(
            results.keys() == inputs.keys(), f"{capture}/{device}: incomplete coordinates at {case}"
        )
    return buckets


def summarize_pairs(rows, capture, device, buckets, inputs):
    for (op, listed, loads, most, clamp), sample in buckets.items():
        if loads:
            continue
        enabled = buckets[op, listed, 1, most, clamp]
        if op == "dynamic":
            require(sample == enabled, f"{capture}/{device}: dynamic load switch changed results")
        changes = Counter()
        right_off = Counter()
        right_on = Counter()
        for bits, coord in inputs.items():
            changes[coord.group] += sample[bits] != enabled[bits]
            if coord.group == "edge":
                for result, count in ((sample[bits], right_off), (enabled[bits], right_on)):
                    if result is not None:
                        width = WIDTH >> result.mip
                        lower = clamped_x(coord.value * width, width)
                        count[coord.denominator] += result.x == lower + 1
        zero_load = load_route(op, 1, capture) and clamp
        sample_mip = most or clamp
        rows.append(
            (
                capture,
                device,
                op,
                listed,
                most,
                clamp,
                sample_mip,
                "zero" if zero_load else sample_mip,
                *(changes[group] for group in GROUPS),
                ",".join(str(right_off[d]) for d in DENOMINATORS),
                "-" if zero_load else ",".join(str(right_on[d]) for d in DENOMINATORS),
            )
        )


def write_tsv(path, header, rows):
    with path.open("w", encoding="ascii", newline="") as file:
        out = csv.writer(file, delimiter="\t", lineterminator="\n")
        out.writerow(header)
        out.writerows(rows)


def summarize(capture_root, out_dir):
    inputs = coordinates()
    evidence, runs, shader_rows = [], [], []
    direct_values = {}
    for capture, listings in CAPTURES.items():
        shaders = list(product(OPCODES, listings, (0, 1)))
        cases = [(*shader, *view) for shader, view in product(shaders, VIEWS)]
        count = len(cases) * len(inputs)
        device_shaders = {}
        for device, adapter in ADAPTERS.items():
            directory = capture_root / capture / device
            build, dumps = inspect_run(directory, adapter, count)
            programs = [inspect_shader(directory, *shader, dumps) for shader in shaders]
            require(
                {item.dxil_sha256 for item in programs} == dumps.keys(),
                f"{capture}/{device}: unmatched runtime DXIL dump",
            )
            device_shaders[device] = programs
            values = directory / "values.tsv"
            buckets = read_values(values, capture, device, cases, inputs)
            if capture == "original":
                direct_values[device] = buckets
            else:
                for case, results in buckets.items():
                    opcode, listed, _, most, clamp = case
                    expected = direct_values[device][opcode, listed, 0, most, clamp]
                    require(results == expected,
                            f"{capture}/{device}: reference sample mismatch for {case}")
            summarize_pairs(evidence, capture, device, buckets, inputs)
            runs.append((capture, device, adapter, count, build, sha256(values)))
        for tag, radeon, nvidia in zip(shaders, device_shaders["radeon"], device_shaders["nvidia"]):
            require(radeon[:-1] == nvidia[:-1], f"{capture}/{tag}: DXIL receipts differ by device")
            shader_rows.append((capture, *tag, *radeon, nvidia.spirv_sha256))

    out_dir.mkdir(parents=True, exist_ok=True)
    write_tsv(
        out_dir / "evidence.tsv",
        (
            "capture",
            "device",
            "opcode",
            "listed",
            "most_detailed_mip",
            "resource_min_lod_clamp",
            "loads_off_mip",
            "loads_on_mip",
            "center_differences_of_80",
            "outer_differences_of_2",
            "edge_differences_of_316",
            "loads_off_right_by_denominator",
            "loads_on_right_by_denominator",
        ),
        evidence,
    )
    write_tsv(
        out_dir / "capture-sha256.tsv",
        (
            "capture",
            "device",
            "adapter",
            "rows",
            "vkd3d_proton_build",
            "values_sha256",
        ),
        runs,
    )
    write_tsv(
        out_dir / "shader-sha256.tsv",
        (
            "capture",
            "opcode",
            "listed",
            "loads",
            "dxil_op",
            "lod_operand",
            "get_dimensions_calls",
            "coordinate_bias_divisions",
            "dxil_sha256",
            "ir_sha256",
            "validation_sha256",
            "dump_stem",
            "radeon_spirv_sha256",
            "nvidia_spirv_sha256",
        ),
        shader_rows,
    )
    print(
        f"Verified {sum(row[3] for row in runs)} labels and {len(shader_rows) * len(ADAPTERS)} "
        f"shader cases across {len(runs)} captures."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="Directory containing original/ and fallback/")
    parser.add_argument(
        "--out", type=Path, required=True, help="Output directory for three TSV files"
    )
    args = parser.parse_args()
    try:
        summarize(args.capture, args.out)
    except (OSError, ValueError) as error:
        parser.exit(status=1, message=f"Verification failed: {error}\n")


if __name__ == "__main__":
    main()
