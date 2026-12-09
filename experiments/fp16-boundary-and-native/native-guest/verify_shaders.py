"""Validate each Larp DXIL container against its actual vkd3d SPIR-V."""

import argparse
import csv
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import sys


def main():
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--results", type=Path, default=here / "results")
    p.add_argument("--out", type=Path, default=here / "evidence-validation")
    p.add_argument("--dxc", default="dxc")
    p.add_argument("--dxv", default="dxv")
    p.add_argument("--spirv-dis", default="spirv-dis")
    p.add_argument("--spirv-val", default="spirv-val")
    args = p.parse_args()
    out = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    out.writerow([
        "run", "shader", "dxil_bytes", "wave_size", "f16_mads", "marked_f16_mads",
        "spirv_f16_fma", "precision_on_fma", "fp16_denorm_preserve", "dxil_sha256", "spirv_sha256",
    ])
    checked = 0
    for trial in sorted(args.results.iterdir()):
        if not trial.is_dir() or not (trial / "dump").is_dir():
            continue
        dest = args.out / trial.name
        dest.mkdir(parents=True, exist_ok=True)
        for shader in sorted(trial.glob("*.dxil")):
            if shader.stem.endswith("-rtz"):
                continue
            checked += 1
            contents = shader.read_bytes()
            ll = subprocess.check_output([args.dxc, "-dumpbin", shader], text=True)
            (dest / f"{shader.stem}.ll").write_text(ll)
            subprocess.run([args.dxv, "-o", dest / shader.name, shader], check=True, capture_output=True)
            [match] = [p for p in (trial / "dump").glob("*.dxil") if p.read_bytes() == contents]
            module = match.with_suffix(".spv")
            subprocess.run(
                [args.spirv_val, "--target-env", "vulkan1.3", module], check=True, capture_output=True
            )
            asm = subprocess.check_output([args.spirv_dis, module], text=True)
            (dest / f"{shader.stem}.spvasm").write_text(asm)
            mad = [line for line in ll.splitlines() if "call half @dx.op.tertiary.f16(i32 46," in line]
            precise = sum("!dx.precise" in call for call in mad)
            expected = 0 if shader.stem == "lane-control" else 2 if "v_pk_fma" in shader.stem else 1
            assert len(mad) == expected
            assert precise == (expected if trial.name.startswith("marked") else 0)
            fma = re.findall(r"(%\w+) = OpExtInst %half %\w+ Fma", asm)
            tags = sum(f"OpDecorate {v} NoContraction" in asm for v in fma)
            assert len(fma) == expected and tags == precise
            wave_sizes = re.findall(r"; WaveSize=(\d+)", ll)
            if trial.name.endswith("-uniform"):
                assert not wave_sizes and "LocalSize 1 1 1" in asm
                wave = "default"
            else:
                [wave] = wave_sizes
                assert trial.name.endswith(f"wave{wave}")
            out.writerow([
                trial.name, shader.stem, len(contents), wave, len(mad), precise,
                len(fma), tags, int("DenormPreserve 16" in asm),
                sha256(contents).hexdigest(), sha256(module.read_bytes()).hexdigest(),
            ])
    assert checked


if __name__ == "__main__":
    main()
