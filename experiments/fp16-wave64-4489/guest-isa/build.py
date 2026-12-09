"""Build code objects differing only in documented kernel mode directives."""

import argparse
from itertools import product
from pathlib import Path
import re
from subprocess import run

HERE = Path(__file__).resolve().parent
MODES = {0: "rne", 3: "rtz"}
DENORMS = {0: "flush", 1: "flush-out", 2: "flush-in", 3: "keep"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("clang")
    parser.add_argument("lld")
    parser.add_argument("out", type=Path)
    parser.add_argument("--arch", default="gfx1036")
    parser.add_argument("--wave", type=int, choices=(32, 64), default=32)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir()
    wave_flag = "-mwavefrontsize64" if args.wave == 64 else "-mno-wavefrontsize64"
    target = ["--target=amdgcn-amd-amdhsa", f"-mcpu={args.arch}", wave_flag]
    base = out / "source.s"
    run([args.clang, *target, "-nogpulib", "-cl-std=CL2.0", "-O2", "-S",
         HERE / "half_probe.cl", "-o", base], check=True)
    src = base.read_text()
    for op in ("v_fma_f16_e64", "v_fmac_f16_e32", "v_pk_fma_f16", "v_pk_add_f16", "v_pk_mul_f16"):
        assert op in src, op
    for rounding, denorm in product(MODES, DENORMS):
        name = f"{MODES[rounding]}-{DENORMS[denorm]}"
        assembly = out / f"{name}.s"
        obj = out / f"{name}.o"
        hsaco = out / f"{name}.hsaco"
        text = src
        for param, value in {"float_round_mode_16_64": rounding, "float_denorm_mode_16_64": denorm,
                             "dx10_clamp": 0, "ieee_mode": 1}.items():
            text, replaced = re.subn(rf"(\.amdhsa_{param}\s+)\d+", rf"\g<1>{value}", text)
            assert replaced == 2, (param, replaced)
        assembly.write_text(text)
        run([args.clang, *target, "-c", assembly, "-o", obj], check=True)
        run([args.lld, "-flavor", "gnu", "-shared", obj, "-o", hsaco], check=True)


if __name__ == "__main__":
    main()
