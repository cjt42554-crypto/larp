"""Match the actual DXIL submissions and decode the paired VKD3D dumps."""

import argparse
from pathlib import Path
import subprocess

parser = argparse.ArgumentParser()
parser.add_argument("dxil", type=Path)
parser.add_argument("dump", type=Path)
parser.add_argument("output", type=Path)
parser.add_argument("--spirv-val", default="spirv-val")
parser.add_argument("--spirv-dis", default="spirv-dis")
args = parser.parse_args()
args.output.mkdir()
for variant in ("mad", "precise-mad", "precise-separate"):
    submitted = (args.dxil / f"{variant}.dxil").read_bytes()
    [reflection] = [p for p in args.dump.glob("*.dxil") if p.read_bytes() == submitted]
    module = reflection.with_suffix(".spv")
    subprocess.run([args.spirv_val, "--target-env", "vulkan1.3", module], check=True)
    subprocess.run([args.spirv_dis, module, "-o", args.output / f"{variant}.spvasm"], check=True)
    print(variant, reflection.stem)
