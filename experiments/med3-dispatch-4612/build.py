#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build one AMDHSA module with four independently configured kernel symbols."""

import argparse
import csv
import hashlib
from itertools import product
from pathlib import Path
import re
import subprocess


HERE = Path(__file__).resolve().parent
CONFIGS = tuple(product((32, 64), (0, 1)))


def metadata():
    start = "\n.amdgpu_metadata\n---\namdhsa.kernels:\n"
    end = "amdhsa.target: amdgcn-amd-amdhsa--gfx1036\namdhsa.version: [1, 2]\n...\n.end_amdgpu_metadata\n"
    records = [f"""  - .name: med3_w{wave}_i{initial}
    .symbol: med3_w{wave}_i{initial}.kd
    .kernarg_segment_size: 20
    .kernarg_segment_align: 8
    .group_segment_fixed_size: 0
    .private_segment_fixed_size: 0
    .max_flat_workgroup_size: 64
    .uniform_work_group_size: 1
    .wavefront_size: {wave}
    .sgpr_count: 10
    .vgpr_count: 16
    .args:
      - .name: inputs
        .size: 8
        .offset: 0
        .value_kind: global_buffer
        .address_space: global
      - .name: outputs
        .size: 8
        .offset: 8
        .value_kind: global_buffer
        .address_space: global
      - .name: requested_ieee
        .size: 4
        .offset: 16
        .value_kind: by_value
""" for wave, initial in CONFIGS]
    return start + "".join(records) + end


def audit(disassembly):
    fragments = re.split(r"(?m)^\w+ <(med3_w\d+_i\d+)>:\s*$", disassembly)
    symbols = dict(zip(fragments[1::2], fragments[2::2], strict=True))
    assert set(symbols) == {f"med3_w{wave}_i{initial}" for wave, initial in CONFIGS}
    for symbol, obj in symbols.items():
        instructions = [line.split("//")[0].strip() for line in obj.splitlines() if line.strip()]
        assert instructions[0] == "s_getreg_b32 s3, hwreg(HW_REG_MODE)", symbol
        assert any(re.match(r"s_load_dword s8, s\[0:1\], 0x10\b", line) for line in instructions), symbol
        write = instructions.index("s_setreg_b32 hwreg(HW_REG_MODE, 9, 1), s8")
        assert instructions[write + 1:write + 4] == [
            "s_nop 7", "s_getreg_b32 s9, hwreg(HW_REG_MODE)", "v_med3_f32 v8, v4, v5, v6"], symbol
        assert ("v_mbcnt_hi_u32_b32" in obj) == ("w64" in symbol), symbol


def audit_descriptors(dump, mask_table):
    spans = [(int(base, 16), bytes.fromhex(data)) for base, data in re.findall(
        r"(?m)^ ([\da-f]+) ((?:[\da-f]{8} ){3}[\da-f]{8})\s{2}", dump)]
    memory = {base + i: x for base, raw in spans for i, x in enumerate(raw)}
    objects = {name: int(base, 16) for base, name in re.findall(
        r"(?m)^([\da-f]+).* \s*(med3_w\d+_i\d+)\.kd$", mask_table)}
    assert len(objects) == len(CONFIGS)
    for wave, initial in CONFIGS:
        name = f"med3_w{wave}_i{initial}"
        address = objects[name]
        raw = bytes(memory[address + i] for i in range(64))
        # AMDHSA kernel descriptor offsets and GFX10 mode control bits.
        rsrc1 = int.from_bytes(raw[48:52], "little")
        properties = int.from_bytes(raw[56:58], "little")
        assert rsrc1 >> 23 & 1 == initial
        assert properties >> 10 & 1 == int(wave == 32)
        yield name, wave, initial, f"{rsrc1:08x}", f"{properties:04x}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clang", default="clang-21")
    parser.add_argument("--lld", default="lld")
    parser.add_argument("--objdump", default="llvm-objdump-21")
    parser.add_argument("--readobj", default="llvm-readobj-21")
    parser.add_argument("--out", type=Path, default=HERE / "build")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    asm = args.out / "module.s"
    asm.write_text((HERE / "probe.s").read_text() + "\n" + metadata())
    obj, module = args.out / "module.o", args.out / "med3-dispatch.hsaco"
    subprocess.run([args.clang, "--target=amdgcn-amd-amdhsa", "-mcpu=gfx1036", "-c", asm, "-o", obj], check=True)
    subprocess.run([args.lld, "-flavor", "gnu", "-shared", obj, "-o", module], check=True)
    def objdump(*options):
        return subprocess.check_output([args.objdump, *options, module.name], cwd=args.out, text=True)

    disassembly = objdump("-d", "--mcpu=gfx1036")
    audit(disassembly)
    (args.out / "disassembly.txt").write_text(disassembly)
    notes = subprocess.check_output([args.readobj, "--notes", module.name], cwd=args.out, text=True)
    (args.out / "notes.txt").write_text(notes)
    with (args.out / "descriptors.tsv").open("w", newline="") as stream:
        table = csv.writer(stream, delimiter="\t", lineterminator="\n")
        table.writerow(("kernel", "wave", "initial_ieee", "compute_pgm_rsrc1", "kernel_code_properties"))
        table.writerows(audit_descriptors(objdump("-s", "-j", ".rodata"), objdump("-t")))
    print(hashlib.sha256(module.read_bytes()).hexdigest(), module.name)


if __name__ == "__main__":
    main()
