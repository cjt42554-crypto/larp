"""Validate and inspect shader modules from a physical D3D12 run."""

import argparse
import csv
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import sys


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT)


def inspect_run(root, tools, precise, writer):
    modules = {}
    for dxil in (root / "shader-dump").glob("*.dxil"):
        modules.setdefault(dxil.read_bytes(), dxil)
    for child in ("checked", "llvm", "spirv"):
        (root / child).mkdir(exist_ok=True)
    containers = sorted((root / "dxil").glob("*.dxil"))
    assert len(containers) == 17, root
    for dxil in containers:
        name = dxil.stem
        raw = dxil.read_bytes()
        checked = root / "checked" / dxil.name
        msg = run(tools.dxv, "-o", checked, dxil)
        assert "Validation succeeded" in msg, msg
        llvm = run(tools.dxc, "-dumpbin", checked)
        (root / "llvm" / f"{name}.ll").write_text(llvm)
        fmad = [line for line in llvm.splitlines() if "call float @dx.op.tertiary.f32(i32 46," in line]
        tags = []
        for instruction in fmad:
            tag = re.search(r"!dx\.precise !(\d+)", instruction)
            if tag:
                node = tag[1]
                assert re.search(rf"^!{node} = !\{{i32 1\}}$", llvm, re.MULTILINE)
                tags.append(node)
        fmas = 2 if name == "lane_pairs-64" else int(not name.startswith(("mad-", "explicit_mul_add-")))
        assert len(fmad) == fmas, (name, fmad, fmas)
        expected_tags = fmas if precise else 0
        assert len(tags) == expected_tags, (name, tags, expected_tags)
        dumped = modules[raw]
        spirv = dumped.with_suffix(".spv")
        run(tools.spirv_val, "--target-env", "vulkan1.3", spirv)
        spvasm = run(tools.spirv_dis, spirv)
        (root / "spirv" / f"{name}.spvasm").write_text(spvasm)
        spv_fmas = set(re.findall(r"(%\w+)\s+= OpExtInst %\w+ %\w+ Fma ", spvasm))
        no_contract = set(re.findall(r"OpDecorate (%\w+) NoContraction", spvasm))
        decorated = spv_fmas & no_contract
        assert len(spv_fmas) == fmas, (name, spv_fmas, fmas)
        assert len(decorated) == expected_tags, (name, decorated, expected_tags)
        writer.writerow([
            root.name, name, sha256(raw).hexdigest(), sha256(checked.read_bytes()).hexdigest(),
            len(fmad), len(tags), dumped.stem, sha256(spirv.read_bytes()).hexdigest(),
            len(spv_fmas), len(decorated), "validated",
        ])


parser = argparse.ArgumentParser()
parser.add_argument("runs", type=Path, nargs="+")
parser.add_argument("--precise-run", action="append", default=[])
parser.add_argument("--dxc", default="dxc")
parser.add_argument("--dxv", default="dxv")
parser.add_argument("--spirv-val", default="spirv-val")
parser.add_argument("--spirv-dis", default="spirv-dis")
args = parser.parse_args()
writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
writer.writerow([
    "run", "shader", "raw_dxil_sha256", "signed_dxil_sha256", "dxil_fmad", "dxil_precise_fmad",
    "vkd3d_dump_name", "spirv_sha256", "spirv_fma", "spirv_precise_fma", "validation",
])
for directory in args.runs:
    inspect_run(directory, args, directory.name in args.precise_run, writer)
