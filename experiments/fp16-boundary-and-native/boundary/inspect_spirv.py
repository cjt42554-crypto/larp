#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Match exact timing DXIL bytes to actual VKD3D captures and count the control flow."""

import argparse
from hashlib import sha256
from pathlib import Path
import re
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--emit", type=Path, default=Path("emit"))
parser.add_argument("--results", type=Path, default=Path("results"))
parser.add_argument("--val", default="spirv-val")
parser.add_argument("--dis", default="spirv-dis")
parser.add_argument("--radv-trace-table", type=Path)
args = parser.parse_args()

print("adapter\tshape\tvariant\tbranch_cond\tselection_merge\tfma\tfmul\tfsub\tnocontraction\t"
      "capture_id\tdxil_sha256\tspirv_sha256")
traces = []
for adapter in ("radeon", "nvidia"):
    capture = args.results / adapter / "timing-ordinary-trace/spirv"
    staged = {p.read_bytes(): p.with_suffix(".spv") for p in capture.glob("*.dxil")}
    for shape in ("dependent", "independent"):
        for variant in ("base", "candidate"):
            path = args.emit / adapter / variant / "timing" / f"{shape}.dxil"
            data = path.read_bytes()
            spv = staged[data]
            subprocess.run([args.val, "--target-env", "vulkan1.3", spv], check=True)
            asm = subprocess.check_output([args.dis, spv], text=True)
            counts = tuple(len(re.findall(expr, asm)) for expr in (
                r"\bOpBranchConditional\b", r"\bOpSelectionMerge\b", r"\bFma\s+%",
                r"\bOpFMul\b", r"\bOpFSub\b", r"\bNoContraction\b",
            ))
            assert counts[:3] == ((64, 64, 64) if variant == "candidate" else (0, 0, 64))
            print("\t".join(map(str, (adapter, shape, variant, *counts, spv.stem,
                                      sha256(data).hexdigest(), sha256(spv.read_bytes()).hexdigest()))))
            if adapter == "radeon" and args.radv_trace_table:
                trace = (capture.parent / "log.txt").read_text()
                name = re.escape(spv.stem)
                section = re.search(rf"^name: {name}\.dxil$(.*?)(?=^name:|^RESULT |\Z)",
                                    trace, re.MULTILINE | re.DOTALL)
                assert section is not None, name
                section = section.group(1)
                waves = re.findall(r"^(?:api|max|min)_subgroup_size: (\d+)$", section, re.MULTILINE)
                assert waves == ["64"] * 3
                assert "workgroup_size: 64, 1, 1" in section
                nir_if = len(re.findall(r"^ +if ", section, re.MULTILINE))
                aco = section.count("p_cbranch_z ")
                machine = section.count("s_cbranch")
                assert nir_if == (64 if variant == "candidate" else 0)
                traces.append((shape, variant, spv.stem, *waves, nir_if, aco, machine))

if args.radv_trace_table:
    header = ("shape\tvariant\tcapture_id\tapi_wave\tmax_wave\tmin_wave\t"
              "nir_if\taco_p_cbranch_z\tdisassembly_s_cbranch")
    args.radv_trace_table.write_text(header + "\n" +
        "".join("\t".join(map(str, row)) + "\n" for row in traces))
