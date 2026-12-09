"""Match byte-identical DXIL submissions and validate captured SPIR-V."""

import argparse
import csv
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import sys

parser = argparse.ArgumentParser()
parser.add_argument("dxil", type=Path)
parser.add_argument("dump", type=Path)
parser.add_argument("output", type=Path)
parser.add_argument("--spirv-val", default="spirv-val")
parser.add_argument("--spirv-dis", default="spirv-dis")
args = parser.parse_args()
args.output.mkdir()
writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
writer.writerow((
    "variant", "dump_id", "dxil_sha256", "spirv_sha256", "fma", "fma_no_contraction", "fmul", "fadd",
    "fmul_no_contraction", "fadd_no_contraction",
))
for variant in ("mad", "precise-mad", "precise-separate"):
    submitted = (args.dxil / f"{variant}.dxil").read_bytes()
    [ref] = [path for path in args.dump.glob("*.dxil") if path.read_bytes() == submitted]
    module = ref.with_suffix(".spv")
    subprocess.run([args.spirv_val, "--target-env", "vulkan1.3", module], check=True)
    text = subprocess.check_output([args.spirv_dis, module], text=True)
    (args.output / f"{variant}.spvasm").write_text(text)
    fma = set(re.findall(r"(%\w+)\s+= OpExtInst %\w+ %\w+ Fma ", text))
    fmul = set(re.findall(r"(%\w+)\s+= OpFMul ", text))
    fadd = set(re.findall(r"(%\w+)\s+= OpFAdd ", text))
    precise = set(re.findall(r"OpDecorate (%\w+) NoContraction", text))
    writer.writerow((variant, ref.stem, sha256(submitted).hexdigest(), sha256(module.read_bytes()).hexdigest(),
                     len(fma), len(fma & precise), len(fmul), len(fadd), len(fmul & precise), len(fadd & precise)))
