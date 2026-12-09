"""Verify the exact shader bytes, physical GPUs, SPIR-V and arithmetic in four runs."""

import argparse
import csv
from hashlib import sha256
from pathlib import Path
import re
import subprocess

from fp_oracle import cases, equal, model


VARIANTS = ("mad", "precise-mad", "precise-separate")
RUNS = {
    "stock-radeon": ("4522cc1", "1002:13c0"),
    "stock-nvidia": ("4522cc1", "10de:2d59"),
    "ge-radeon": ("020fc944", "1002:13c0"),
    "ge-nvidia": ("020fc944", "10de:2d59"),
}


def count_fp_ops(text):
    decorations = set(re.findall(r"OpDecorate\s+(%\S+)\s+NoContraction\s*$", text, re.M))
    counts = []
    for pattern in (r"OpExtInst .*\sFma ", r"OpFMul\b", r"OpFAdd\b"):
        results = re.findall(r"^\s*(%\S+)\s+=\s+" + pattern, text, re.M)
        counts.extend([len(results), sum(result in decorations for result in results)])
    return counts


def score(rows, vectors):
    assert len(rows) == len(vectors) == 131
    scores = [0, 0, 0, 0]
    for i, (row, (label, args)) in enumerate(zip(rows, vectors, strict=True)):
        assert int(row["case"]) == i, (i, row)
        assert tuple(int(row[label], 16) for label in "abc") == args, (i, row)
        result = int(row["result"], 16)
        offset = 2 if label.startswith("zero-") else 0
        scores[offset] += equal(model(*args, fused=True, legacy=False), result)
        scores[offset + 1] += equal(model(*args, fused=False, legacy=False), result)
    return [*scores, rows[0]["result"], rows[1]["result"]]


def inspect(meta):
    digest = {}
    for variant in VARIANTS:
        data = (meta.dxil / f"{variant}.dxil").read_bytes()
        digest[variant] = (data, sha256(data).hexdigest())

    vectors = cases()
    for name, (build, gpu) in RUNS.items():
        run = meta.scratch / name
        transcript = (run / "console.log").read_text()
        assert re.search(r"^info:\s+Game: larp\.exe\s*$", transcript, re.M), name
        assert re.search(r"vkd3d-proton - build: " + build, transcript), (name, build)
        assert re.search(r"system32.*d3d12core\.dll.*native", transcript, re.I), name
        assert f"ADAPTER {gpu} flags=0x0" in transcript, (name, gpu)
        assert "1 passed; 0 failed" in transcript
        with (run / "readback.tsv").open() as file:
            rows = list(csv.DictReader(file, delimiter="\t"))
        assert len(rows) == 393, name
        for variant in VARIANTS:
            original, dxil_hash = digest[variant]
            [dump] = [file for file in (run / "dump").glob("*.dxil") if file.read_bytes() == original]
            module = dump.with_suffix(".spv")
            subprocess.run([meta.spirv_val, "--target-env", "vulkan1.3", module], check=True)
            text = subprocess.check_output([meta.spirv_dis, module], text=True)
            ops = count_fp_ops(text)
            assert ops == {
                "mad": [1, 0, 0, 0, 0, 0],
                "precise-mad": [0, 0, 1, 1, 1, 1] if name.startswith("stock") else [1, 1, 0, 0, 0, 0],
                "precise-separate": [0, 0, 1, 1, 1, 1],
            }[variant], (name, variant, ops)
            readings = score([row for row in rows if row["path"] == variant], vectors)
            print(name, variant, *readings, *ops, dxil_hash, sha256(module.read_bytes()).hexdigest(), sep="\t")
            if meta.disassemble:
                (run / f"{variant}.spvasm").write_text(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scratch", type=Path)
    parser.add_argument("dxil", type=Path)
    parser.add_argument("--spirv-val", default="spirv-val")
    parser.add_argument("--spirv-dis", default="spirv-dis")
    parser.add_argument("--disassemble", action="store_true")
    options = parser.parse_args()
    print(
        "run", "shader", "finite_fused_of_51", "finite_separate_of_51",
        "zero_fused_of_80", "zero_separate_of_80", "positive_witness", "negative_witness",
        "spv_fma", "spv_fma_nocontract", "spv_mul", "spv_mul_nocontract",
        "spv_add", "spv_add_nocontract", "dxil_sha256", "spv_sha256", sep="\t",
    )
    inspect(options)


if __name__ == "__main__":
    main()
