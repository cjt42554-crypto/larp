"""Validate the hardware SPIR-V and match each shader to the submitted DXIL."""

import argparse
import csv
import hashlib
from pathlib import Path
import re
import subprocess
import sys


VARIANTS = {
    "mad": "ext:Fma:ordinary",
    "precise-mad": "ext:Fma:precise",
    "precise-separate": "OpFMul:precise, OpFAdd:precise",
}


def dxil_check(shader, variant, wave):
    text = shader.with_suffix(".ll").read_text()
    assert f"; WaveSize={wave}" in text
    bitcast_to = re.findall(r"(?m)^ +%\d+ = bitcast i16 %\d+ to half$", text)
    bitcast_from = re.findall(r"(?m)^ +%\d+ = bitcast half %\d+ to i16$", text)
    assert len(bitcast_to) == 3 and len(bitcast_from) == 1
    assert not re.search(r"\b(fptrunc|fpext|uitofp|sitofp|fptoui|fptosi)\b", text)
    mad = re.findall(r"(?m)^ +%\d+ = call half @dx\.op\.tertiary\.f16\(i32 46,.*$", text)
    separate = re.findall(r"(?m)^ +%\d+ = (fadd|fmul) half .*$", text)
    if variant == "precise-separate":
        assert not mad and separate == ["fmul", "fadd"]
    else:
        [op] = mad
        assert ("!dx.precise " in op) == (variant == "precise-mad")
        assert not separate


def actual_spirv(shader, directory):
    inputs = shader.read_bytes()
    [ref] = [p for p in directory.glob("*.dxil") if inputs == p.read_bytes()]
    return ref.with_suffix(".spv")


def spirv_check(module, dst, args):
    subprocess.run([args.val, "--target-env", "vulkan1.3", module], check=True)
    subprocess.run([args.dis, module, "-o", dst], check=True)
    text = dst.read_text()
    [float16] = re.findall(r"(?m)^ *(%[\w]+) = OpTypeFloat 16$", text)
    assert " OpFConvert " not in text
    decorations = set(re.findall(r"OpDecorate (%[\w]+) NoContraction", text))
    arithmetic = []
    for line in text.splitlines():
        match = re.match(rf" *(%[\w]+) = (OpFAdd|OpFMul|OpExtInst) {float16} (.*)$", line)
        if match is None:
            continue
        name, operation, tail = match.groups()
        if operation == "OpExtInst":
            _, intrinsic, *_ = tail.split()
            operation = f"ext:{intrinsic}"
        tag = "precise" if name in decorations else "ordinary"
        arithmetic.append(f"{operation}:{tag}")
    denorm_preserve = bool(re.search(r"OpExecutionMode %\w+ DenormPreserve 16$", text, re.M))
    return ", ".join(arithmetic), denorm_preserve


def main():
    root = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--val", default="spirv-val")
    p.add_argument("--dis", default="spirv-dis")
    p.add_argument("--dxil", type=Path, default=root / "repro-dxil")
    p.add_argument("--results", type=Path, default=root / "repro-results")
    args = p.parse_args()
    output = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    output.writerow([
        "adapter", "wave", "variant", "dxil_sha256", "vk_dump", "spv_sha256",
        "denorm_preserve_f16", "f16_arithmetic",
    ])
    checked = 0
    for adapter, waves in (("radeon", (32, 64)), ("nvidia", (32,)), ("nvidia-explicit-denorm", (32,))):
        driver = args.results / f"driver-{adapter}"
        if not driver.is_dir():
            continue
        checked += 1
        dst = args.results / f"spvasm-{adapter}"
        dst.mkdir(exist_ok=True)
        for wave in waves:
            for variant, expected_ops in VARIANTS.items():
                stem = f"{variant}-wave{wave}"
                shader = args.dxil / f"{stem}.dxil"
                dxil_check(shader, variant, wave)
                module = actual_spirv(shader, driver)
                ops, denorm_preserve = spirv_check(module, dst / f"{stem}.spvasm", args)
                assert ops == expected_ops
                assert denorm_preserve == (adapter != "nvidia")
                output.writerow([
                    adapter, wave, variant, hashlib.sha256(shader.read_bytes()).hexdigest(),
                    module.stem, hashlib.sha256(module.read_bytes()).hexdigest(), int(denorm_preserve),
                    ops,
                ])
            mad = (dst / f"mad-wave{wave}.spvasm").read_text().splitlines()
            precise = (dst / f"precise-mad-wave{wave}.spvasm").read_text().splitlines()
            dxil_name = re.compile(r'OpString "[0-9a-f]+\.dxil"')
            assert [line for line in mad if not dxil_name.search(line)] == [
                line for line in precise if not dxil_name.search(line) and "NoContraction" not in line
            ]
        if adapter == "nvidia-explicit-denorm" and (args.results / "driver-nvidia").is_dir():
            control = {
                "OpCapability DenormPreserve",
                'OpExtension "SPV_KHR_float_controls"',
                "OpExecutionMode %main DenormPreserve 16",
            }
            for variant in VARIANTS:
                name = f"{variant}-wave32.spvasm"
                with_preserve = (dst / name).read_text().splitlines()
                default = (args.results / "spvasm-nvidia" / name).read_text().splitlines()
                assert {line.strip() for line in with_preserve if line not in default} == control
                assert [line for line in with_preserve if line.strip() not in control] == default
    assert checked, f"No vkd3d-proton dumps in {args.results}"


if __name__ == "__main__":
    main()
