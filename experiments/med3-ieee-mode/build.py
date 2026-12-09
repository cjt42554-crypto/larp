#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build gfx1036 HIP code objects with documented kernel descriptor presets."""

import argparse
import csv
import hashlib
from itertools import product
from pathlib import Path
import re
import subprocess


HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clang", default="clang++-21")
    parser.add_argument("--lld", default="ld.lld")
    parser.add_argument("--objdump")
    parser.add_argument("--out", type=Path, default=HERE / "build")
    parser.add_argument("--explicit-ieee", action="store_true",
                        help="test in-shader MODE.IEEE writes starting from the opposite preset")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    with (args.out / "manifest.tsv").open("w", newline="", encoding="utf-8") as manifest:
        writer = csv.writer(manifest, delimiter="\t", lineterminator="\n")
        writer.writerow(["wave", "ieee", "dx10", "denorm", "initial_ieee", "code_object", "sha256", "med3_encoding"])
        for wave in (32, 64):
            args_wave = ["-Xarch_device", f"-mwavefrontsize{wave}"]
            if wave == 64:
                args_wave.append("-DPROBE_WAVE64")
            asm = args.out / f"initial-w{wave}.s"
            subprocess.run([args.clang, "-x", "hip", "--cuda-device-only", "--offload-arch=gfx1036",
                            "-nogpuinc", "-nogpulib", "-O2", "-S", *args_wave,
                            HERE / "med3_probe.hip", "-o", asm], check=True)
            source = asm.read_text(encoding="utf-8")
            assert re.search(rf"\.amdhsa_wavefront_size32\s+{int(wave == 32)}\b", source)
            assert "s_setreg" not in source and f".wavefront_size: {wave}" in source

            modes = product((0, 1), (0,), (0,)) if args.explicit_ieee else product((0, 1), (0, 1), range(4))
            for ieee, dx10, denorm in modes:
                desc = source
                initial_ieee = 1 - ieee if args.explicit_ieee else ieee
                for field, value in (("ieee_mode", initial_ieee), ("dx10_clamp", dx10), ("float_denorm_mode_32", denorm)):
                    desc, count = re.subn(rf"(\.amdhsa_{field}\s+)\d+", rf"\g<1>{value}", desc)
                    assert count == 1
                name = f"w{wave}-i{ieee}-x{dx10}-d{denorm}"
                if args.explicit_ieee:
                    # Only touch the documented per-wave floating-point IEEE bit. A
                    # scalar delay separates the write from the arithmetic and MODE read.
                    name += f"-set{ieee}"
                    write = f"\ts_setreg_imm32_b32 hwreg(HW_REG_MODE, 9, 1), {ieee}\n\ts_nop 7\n"
                    desc, count = re.subn(r"(?m)^(\s*v_med3_f32\s)", write + r"\1", desc)
                    assert count == 1
                assembly = args.out / f"{name}.s"
                obj = args.out / f"{name}.o"
                hsaco = args.out / f"{name}.hsaco"
                assembly.write_text(desc, encoding="utf-8")
                asm_wave = ["-mwavefrontsize64"] if wave == 64 else ["-mno-wavefrontsize64"]
                subprocess.run([args.clang, "--target=amdgcn-amd-amdhsa", "-mcpu=gfx1036", *asm_wave,
                                "-c", assembly, "-o", obj], check=True)
                subprocess.run([args.lld, "-flavor", "gnu", "-shared", obj, "-o", hsaco], check=True)
                encoding = ""
                if args.objdump:
                    disassembly = subprocess.check_output([args.objdump, "-d", "--mcpu=gfx1036", hsaco], text=True)
                    (args.out / f"{name}.dis").write_text(disassembly, encoding="utf-8")
                    (opcode,) = [line.strip() for line in disassembly.splitlines() if "v_med3_f32" in line]
                    assert "s_getreg_b32" in disassembly and "v_min3_f32" in disassembly
                    assert ("v_mbcnt_hi_u32_b32" in disassembly) == (wave == 64)
                    assert ("s_setreg_imm32_b32" in disassembly) == args.explicit_ieee
                    encoding = opcode.replace("\t", " ")
                writer.writerow([wave, ieee, dx10, denorm, initial_ieee, hsaco.name,
                                 hashlib.sha256(hsaco.read_bytes()).hexdigest(), encoding])


if __name__ == "__main__":
    main()
