#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate the four RADV shader statistics records against pinned shader identities."""

import argparse
import csv
from hashlib import sha256
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parent
ASSEMBLY = re.compile(r"^[ \t]+([a-z][a-z_0-9]+)\b([^;\n]*);[ \t]+([0-9a-fA-F]{8}(?: +[0-9a-fA-F]{8})*)[ \t]*$", re.M)
STATS = r"(?s)^\*\*\* SHADER STATS \*\*\*\n(.+?)^\*{10,}$"
METRICS = (
    ("SGPRs", "sgprs"), ("VGPRs", "vgprs"), ("Spilled SGPRs", "spilled_sgprs"),
    ("Spilled VGPRs", "spilled_vgprs"), ("LDS size", "lds_bytes_per_workgroup"),
    ("Scratch size", "scratch_bytes_per_wave"), ("Code size", "native_code_bytes"),
    ("Subgroups per SIMD", "radv_wave32_equivalent_slots_per_simd"), ("Instructions", "instructions"),
    ("Branches", "branches"), ("Hash", "aco_code_and_constants_crc32"),
)


def digest_bytes(data):
    return sha256(data).hexdigest()


def expect(condition, message):
    if not condition:
        raise ValueError(message)


def unique_line(text, pattern):
    values = re.findall(pattern, text, re.M)
    expect(len(values) == 1, f"Expected one {pattern!r}, got {len(values)}")
    return values[0]


def shader_section(log, shader):
    name = f"name: {shader}.dxil\n"
    expect(log.count(name) == 1, f"Expected one named shader {shader}")
    return log.split(name, 1)[1].split("\nshader: ", 1)[0]


def instruction_bytes(assembly):
    return b"".join(int(word, 16).to_bytes(4, "little") for _, _, words in assembly for word in words.split())


def capture_excerpt(capture, source, historical):
    folder = capture / source["role"]
    shader = source["vkd3d_shader"]
    for name, hash_field in ((f"{shader}.dxil", "dxil_sha256"), (f"{shader}.spv", "spirv_sha256"),
                             ("f8ec4909d75337c9.rs", "root_signature_sha256")):
        actual = (folder / "spirv" / name).read_bytes()
        expect(digest_bytes(actual) == source[hash_field], f"Unexpected SHA-256 for {source['role']}/{name}")
    log = (folder / "compile.log").read_text()
    expect("ADAPTER 1002:13c0 FLAGS 0x0" in log, "Unexpected adapter")
    expect("radv 26.2.4" in log and "020fc9441762f67+" in log, "Unexpected driver or runtime")

    section = shader_section(log, shader)
    assembly = ASSEMBLY.findall(section)
    buffers = instruction_bytes(assembly)
    actual_hash = digest_bytes(buffers)
    expect(actual_hash == source["original_isa_sha256"], f"Native instruction bytes changed for {source['role']}")
    if historical is not None:
        previous = ASSEMBLY.findall(shader_section(historical, shader))
        expect(assembly == previous, f"Historical instruction stream differed for {source['role']}")

    stats = unique_line(section, STATS)
    # The DXIL includes residual control-flow. Count the actual machine
    # branches and explicit EXEC writes after ACO lowering.
    branches = sum("branch" in op for op, _, _ in assembly)
    exec_write = re.compile(r"^\s*exec(?:_lo|_hi)?\s*,")
    writes = [(op, args.strip()) for op, args, _ in assembly if exec_write.match(args)]
    masked = sum(op == "s_and_b64" for op, _ in writes)
    restored = sum(op == "s_mov_b64" for op, _ in writes)
    expect(masked + restored == len(writes), "Unexpected EXEC write")
    expect(len(buffers) == int(unique_line(stats, r"^Code size: (\d+)$")), "Size differs from assembly")
    expect(len(assembly) == int(unique_line(stats, r"^Instructions: (\d+)$")), "Instruction count differs from assembly")
    expect(branches == int(unique_line(stats, r"^Branches: (\d+)$")), "Branch count differs from assembly")

    fields = [
        f"name: {shader}.dxil",
        f"workgroup_size: {unique_line(section, r'^workgroup_size: (.+)$')}",
        f"api_subgroup_size: {unique_line(section, r'^api_subgroup_size: ([0-9]+)$')}",
        f"min_subgroup_size: {unique_line(section, r'^min_subgroup_size: ([0-9]+)$')}",
        f"max_subgroup_size: {unique_line(section, r'^max_subgroup_size: ([0-9]+)$')}",
        "*** SHADER STATS ***", stats.rstrip(), "********************",
        f"ISA SHA-256: {actual_hash}",
        f"ISA instructions: {len(assembly)}",
        f"ISA branches: {branches}",
        f"ISA EXEC mask writes: {masked}",
        f"ISA EXEC restores: {restored}",
        f"PSO_READY {unique_line(log, r'^PSO_READY ([0-9]+) DXIL bytes$')} DXIL bytes",
    ]
    if writes:
        fields.append("First two explicit EXEC writes in the driver disassembly:")
        fields.extend(f"{op} {args}" for op, args in writes[:2])
    return "\n".join(fields) + "\n"


def read_result(log, source):
    role = source["role"]
    shape, variant = role.split("-", 1)
    expected_name = f"{source['vkd3d_shader']}.dxil"
    expect(unique_line(log, r"^name: (.+)$") == expected_name, f"Unexpected shader for {role}")
    expect(unique_line(log, r"^workgroup_size: (.+)$") == "64, 1, 1", f"Unexpected workgroup for {role}")
    for field in ("api_subgroup_size", "min_subgroup_size", "max_subgroup_size"):
        expect(unique_line(log, rf"^{field}: (\d+)$") == "64", f"Unexpected {field} for {role}")
    expect(unique_line(log, r"^ISA SHA-256: ([0-9a-f]{64})$") == source["original_isa_sha256"],
           f"Unexpected original ISA SHA-256 for {role}")
    expect(unique_line(log, r"^PSO_READY (\d+) DXIL bytes$") == source["dxil_bytes"],
           f"Unexpected DXIL size for {role}")
    stats = unique_line(log, STATS)
    result = {"shape": shape, "variant": variant, "wave_width": 64}
    for label, key in METRICS:
        result[key] = int(unique_line(stats, rf"^{re.escape(label)}: (\d+)$"))
    expect(result["instructions"] == int(unique_line(log, r"^ISA instructions: (\d+)$")), f"Instruction count for {role}")
    expect(result["branches"] == int(unique_line(log, r"^ISA branches: (\d+)$")), f"Branch count for {role}")
    result["isa_exec_masks"] = int(unique_line(log, r"^ISA EXEC mask writes: (\d+)$"))
    result["isa_exec_restores"] = int(unique_line(log, r"^ISA EXEC restores: (\d+)$"))
    expect(result["radv_wave32_equivalent_slots_per_simd"] % 2 == 0, f"Unexpected wave slot normalization for {role}")
    result["static_wave64_per_simd"] = result["radv_wave32_equivalent_slots_per_simd"] // 2
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--historical", type=Path, help="Optional original RADV diagnostic run")
    args = parser.parse_args()
    if bool(args.capture) != bool(args.out) or (args.historical and not args.capture):
        parser.error("pass --capture and --out together, optionally with --historical")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
    historical = args.historical.read_text() if args.historical else None
    results = []
    try:
        with (ROOT / "shader-identities.tsv").open(newline="") as stream:
            for row in csv.DictReader(stream, delimiter="\t"):
                name = f"{row['role']}.txt"
                if args.capture:
                    log = capture_excerpt(args.capture, row, historical)
                    (args.out / name).write_text(log)
                else:
                    log = (ROOT / "stats" / name).read_text()
                results.append(read_result(log, row))
        expect(len(results) == 4, "Expected four shader results")
    except (ValueError, OSError) as error:
        sys.exit(str(error))
    writer = csv.DictWriter(sys.stdout, delimiter="\t", lineterminator="\n", fieldnames=list(results[0]))
    writer.writeheader()
    writer.writerows(results)


if __name__ == "__main__":
    main()
