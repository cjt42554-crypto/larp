"""Check the exact host startup observations and calibration shader dump."""

import argparse
import csv
from hashlib import sha256
from pathlib import Path
import re
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("run_root", type=Path, help="parent of the four fresh run directories")
parser.add_argument("output", type=Path)
parser.add_argument("--spirv-dis", default="spirv-dis")
parser.add_argument("--spirv-val", default="spirv-val")
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
EXPECTED = (
    ("ge-radeon", "020fc9441762f67+", "1002:13c0", True),
    ("ge-nvidia", "020fc9441762f67+", "10de:2d59", False),
    ("stock-radeon", "4522cc1a8b1347f", "1002:13c0", False),
    ("stock-nvidia", "4522cc1a8b1347f", "10de:2d59", False),
)
DXIL = {
    "fb538a96a7fc71ee894b408161407953ec687025386f4b9db972eb300fb98b88": "ordinary",
    "e642f569ca7ed8937837460c5054444420b96ba670812be7782dc76ffaa22bf9": "precise",
}

def math_ops(code):
    decorated = set(re.findall(r"\bOpDecorate (%\w+) NoContraction\b", code))
    rows = []
    for line in code.splitlines():
        match = re.fullmatch(r"\s*(%\w+) = (?:Op(FMul|FAdd)|OpExtInst \S+ \S+ (Fma))\b.*", line)
        if match:
            target, basic, extended = match.groups()
            rows.append((target, basic or extended))
    return [
        count
        for name in ("Fma", "FMul", "FAdd")
        for count in (
            sum(operation == name for _, operation in rows),
            sum(operation == name and target in decorated for target, operation in rows),
        )
    ]


with (args.output / "host-observations.tsv").open("w", newline="") as host_file, \
     (args.output / "probe-dumps.tsv").open("w", newline="") as shader_file:
    host = csv.writer(host_file, delimiter="\t", lineterminator="\n")
    shader = csv.writer(shader_file, delimiter="\t", lineterminator="\n")
    host.writerow(("run", "runtime_build", "dxgi_pci", "dxgi_flags", "wine", "precise", "host_us", "calibration_dxil_count"))
    shader.writerow(("run", "shader", "dxil_sha256", "spirv_sha256", "fma", "fma_nocontract", "fmul", "fmul_nocontract", "fadd", "fadd_nocontract"))
    for name, wanted_build, wanted_pci, wanted_policy in EXPECTED:
        directory = args.run_root / name
        log = (directory / "console.log").read_text()
        build, = re.findall(r"vkd3d-proton - build: ([0-9a-f+]+)", log)
        assert build == wanted_build
        assert re.search(r'Loaded L".*\\\\system32\\\\d3d12core\.dll".*native', log)
        assert log.count("test result: ok. 1 passed;") == 1
        firmware, = re.findall(r"^PRODUCTION_FMA_HOST (.+)$", log, re.MULTILINE)
        fields = dict(pair.split("=") for pair in firmware.split())
        assert fields["PCI"] == wanted_pci and fields["WINE"] == "true"
        assert int(fields["FLAGS"], 16) & 3 == 0
        assert fields["PRECISE"] == ("true" if wanted_policy else "false")
        dxils = sorted((directory / "dump").glob("*.dxil"))
        assert len(dxils) == (2 if wanted_pci.startswith("1002:") else 0)
        actual_names = set()
        for code in dxils:
            dxil_sha = sha256(code.read_bytes()).hexdigest()
            form = DXIL[dxil_sha]
            actual_names.add(form)
            spv = code.with_suffix(".spv")
            subprocess.run([args.spirv_val, "--target-env", "vulkan1.3", spv], check=True)
            asm = subprocess.check_output([args.spirv_dis, spv], text=True)
            ops = math_ops(asm)
            assert ops[0] == (0 if name == "stock-radeon" and form == "precise" else 1)
            assert ops[1] == int(name == "ge-radeon" and form == "precise")
            assert (ops[5] > 0) == (name == "stock-radeon" and form == "precise")
            shader.writerow((name, form, dxil_sha, sha256(spv.read_bytes()).hexdigest(), *ops))
        assert actual_names == ({"ordinary", "precise"} if wanted_pci.startswith("1002:") else set())
        host.writerow((name, build, fields["PCI"], fields["FLAGS"], fields["WINE"], fields["PRECISE"], fields["STARTUP_US"], len(dxils)))
