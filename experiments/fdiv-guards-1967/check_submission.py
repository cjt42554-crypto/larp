#!/usr/bin/env python3
"""Verify the negative-divisor DXIL and its arithmetic after backend translation."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess

DIGEST = "4df1840e4410de4d16a718dd0671f1f2cec590229a93a4ab4b30756e2520d052"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def inspect(dump, tool):
    binaries = [p for p in dump.glob("*.dxil") if digest(p) == DIGEST]
    assert len(binaries) == 1, "expected the recorded negative-divisor DXIL once"
    module = binaries[0].with_suffix(".spv")
    ir = subprocess.check_output([tool, module], text=True)
    lines = [line.strip() for line in ir.splitlines() if " = " in line]
    defs = dict(line.split(" = ", 1) for line in lines)
    selects = [(key, op.split()) for key, op in defs.items() if op.startswith("OpSelect %float ")]
    assert len(selects) == 1
    result, (_, _, guard, zero, product) = selects[0]
    assert defs[zero] == "OpConstant %float 0"
    mul, kind, lhs, rhs = defs[product].split()
    assert (mul, kind) == ("OpFMul", "%float")
    div, kind, numerator, divisor = defs[lhs].split()
    assert (div, kind) == ("OpFDiv", "%float")
    assert defs[divisor] == "OpConstant %float -255"
    assert all(defs[v].startswith("OpConvertUToF %float ") for v in (numerator, rhs))
    combine, kind, left, right = defs[guard].split()
    assert (combine, kind) == ("OpLogicalOr", "%bool")
    assert {defs[left], defs[right]} == {f"OpFOrdEqual %bool {v} {zero}" for v in (lhs, rhs)}
    assert any(op == f"OpBitcast %uint {result}" for op in defs.values())
    return digest(module)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path, help="contains radeon/dump and nvidia/dump")
    cli.add_argument("--dis", default="spirv-dis")
    args = cli.parse_args()
    print("gpu\tdxil_sha256\tspirv_sha256\tguard")
    for card in ("radeon", "nvidia"):
        value = inspect(args.root / card / "dump", args.dis)
        print(f"{card}\t{DIGEST}\t{value}\tselect(quotient==0 OR rhs==0,+0,product)")
