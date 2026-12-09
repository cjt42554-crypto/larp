#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Audit the diagnostic shaders and match each full GPU readback to the oracle."""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
import re
from struct import pack
import subprocess


ADAPTERS = ("radeon", "nvidia")
SHAPES = ("fma-dependent", "fma-independent", "fmac-dependent", "fmac-independent")
VARIANTS = ("baseline", "exploratory")
LANES = 131_072
SPIRV_OPS = {
    "Fma": r"^\s*(%\S+) = OpExtInst .* Fma ",
    "FMul": r"^\s*(%\S+) = OpFMul ",
    "FAdd": r"^\s*(%\S+) = OpFAdd ",
}
ISA_OPS = re.compile(
    r"^\s+(v_(?:fma|fmac|fmamk|fmaak|mad|mac|mul|add)_f32)(?:_e(?:32|64))?\s+",
    re.M,
)


def verify_readbacks(root):
    print("adapter\tshape\tbytes_per_variant\tmatching_dwords_per_variant\treadback_sha256")
    for adapter in ADAPTERS:
        for shape in SHAPES:
            oracle = root / "oracle" / (shape.split("-")[1] + ".expected")
            words = [int(v, 16) for v in oracle.read_text().split()]
            assert len(words) == 8 * 4, oracle
            expected = pack("<32I", *words) * (LANES // 8)
            for name in ("base", "patch"):
                result = root / "results" / adapter / "paired" / f"{shape}.{name}.bin"
                assert result.read_bytes() == expected, result
            print(adapter, shape, len(expected), LANES * 4, sha256(expected).hexdigest(), sep="\t")


def radv_shaders(log):
    sections = re.split(r"(?=^shader: MESA_SHADER_)", log.read_text(), flags=re.M)
    shaders = defaultdict(list)
    for section in sections:
        name = re.search(r"^name: ([0-9a-f]+)\.dxil$", section, re.M)
        if not name:
            continue
        assert re.search(r"^workgroup_size: 64, 1, 1$", section, re.M), name[1]
        for prefix in ("api", "min", "max"):
            assert re.search(rf"^{prefix}_subgroup_size: 64$", section, re.M), name[1]
        _, _, disasm = section.partition("\ndisasm:\n")
        assert disasm, name[1]
        disasm = disasm.partition("\n\n")[0]
        words = [word for line in disasm.splitlines() for word in line.partition(";")[2].split()]
        isa = b"".join(pack("<I", int(word, 16)) for word in words)
        shaders[name[1]].append((Counter(ISA_OPS.findall(disasm)), sha256(isa).hexdigest()))
    return shaders


def inspect_shaders(root, disassembler, require_full_isa):
    print("adapter\tvariant\tshape\tdxil_sha256\tvkd3d_id\tfma\tfmul\tfadd\t"
          "no_contraction\tno_contraction_fma\tno_contraction_pair\tradv_wave\t"
          "radv_psos\tradv_add_or_mad\tradv_fp32_alu\tradv_isa_sha256")
    for adapter in ADAPTERS:
        diagnostic = root / "results" / adapter / "wave-proof"
        dump = {f.read_bytes(): f for f in (diagnostic / "spirv").glob("*.dxil")}
        radeon = adapter == "radeon"
        isa = radv_shaders(diagnostic / "console.log") if radeon else {}
        for variant in VARIANTS:
            for shape in SHAPES:
                source = root / variant / adapter / f"{shape}.dxil"
                shader = source.read_bytes()
                found = dump[shader]
                asm = subprocess.check_output([disassembler, found.with_suffix(".spv")], text=True)
                results = {op: set(re.findall(pattern, asm, re.M)) for op, pattern in SPIRV_OPS.items()}
                nc = set(re.findall(r"^\s*OpDecorate (%\S+) NoContraction\s*$", asm, re.M))
                isa_stats = ["n/a"] * 5
                if radeon:
                    counts = isa[found.stem]
                    assert len(counts) == 2 and counts[0] == counts[1], found
                    ops, isa_hash = counts[0]
                    survivors = ops.total() - ops["v_mul_f32"]
                    if require_full_isa:
                        assert survivors == 32, (found, ops)
                    isa_names = ",".join(f"{op}:{n}" for op, n in sorted(ops.items()))
                    isa_stats = ["64", str(len(counts)), str(survivors), isa_names, isa_hash]
                print(adapter, variant, shape, sha256(shader).hexdigest(), found.stem,
                      *(len(results[op]) for op in SPIRV_OPS),
                      len(nc), len(nc & results["Fma"]), len(nc & (results["FMul"] | results["FAdd"])),
                      *isa_stats, sep="\t")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("readbacks", "shaders"))
    parser.add_argument("root", type=Path, help="directory containing baseline, exploratory and results")
    parser.add_argument("--spirv-dis", default="spirv-dis")
    parser.add_argument("--require-full-radv-isa", action="store_true")
    args = parser.parse_args()
    if args.action == "readbacks":
        verify_readbacks(args.root)
    else:
        inspect_shaders(args.root, args.spirv_dis, args.require_full_radv_isa)


if __name__ == "__main__":
    main()
