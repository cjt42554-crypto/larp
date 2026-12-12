#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Audit compiled matrices, the exact DXIL submitted to D3D12 and RADV wave sizes."""

import argparse
from collections import Counter
import csv
from hashlib import sha256
from pathlib import Path
import re
import subprocess


def write_table(path, fields, rows):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def validate(tool, artifact, *flags):
    result = subprocess.run(
        [tool, *flags, artifact], text=True, check=True, capture_output=True
    )
    return result.stdout + result.stderr


def compile_matrix(reduction, dxv, dxc):
    programs = {}
    for role in ("base", "head"):
        path = reduction / role / "radeon" / "compile"
        rows = re.findall(r"REDUCE_COMPILE\t([^\t]+)\t([^\t]+)\t([^\r\n]+)",
                          (path / "full.log").read_text())
        assert len(rows) == len({row[0] for row in rows}) == 32, role
        programs[role] = {}
        for name, status, ci in rows:
            artifact = path / (name + ".dxil")
            if status == "supported":
                assert artifact.stat().st_size == int(ci)
                assert "validation succeeded" in validate(dxv, artifact).lower()
                wave = re.search(r"-wave(32|64)-", name).group(1)
                assert re.search(r"WaveSize\s*=\s*" + wave + r"\b", validate(dxc, artifact, "-dumpbin"))
                record = (status, ci, digest(artifact))
            else:
                assert status == "refused" and "a wave sum of 16-bit floats" in ci
                assert not artifact.exists()
                record = (status, ci, "-")
            programs[role][name] = record
    assert programs["base"].keys() == programs["head"].keys()
    transitions = Counter()
    result = []
    for name, base in sorted(programs["base"].items()):
        head = programs["head"][name]
        transitions[(base[0], head[0])] += 1
        result.append((name, *base, *head))
    assert transitions == {("supported", "supported"): 10, ("refused", "refused"): 14,
                           ("refused", "supported"): 8}
    print("Compile transitions:", dict(transitions))
    return result, programs


def physical(reduction, programs, spirvval):
    all_rows = []
    readbacks = {}
    for role, adapter, mode, wave in (
        ("base", "radeon", "full", 64), ("base", "nvidia", "full", 32),
        ("base", "nvidia", "masked", 32), ("head", "radeon", "full", 64),
        ("head", "radeon", "masked", 64), ("head", "nvidia", "full", 32),
        ("head", "nvidia", "masked", 32),
    ):
        path = reduction / role / adapter / mode
        log = (path / "full.log").read_text()
        assert re.search(r"^test result: ok\. 1 passed;", log, re.M), (role, adapter, mode)
        pci = "1002:13c0" if adapter == "radeon" else "10de:2d59"
        assert f"REDUCE_DEVICE\t{pci}\tflags=0\tmin=32\tmax={wave}" in log
        data = Path(role, adapter, mode, "readback.tsv")
        readback_hash = digest(reduction / data)
        assert readback_hash == readbacks.setdefault(mode, readback_hash)
        submitted = {digest(item): item for item in (path / "dumps").glob("*.dxil")}
        assert len(submitted) == 2, (role, adapter, mode)
        for pattern in ("mixed", "pairs"):
            name = f"{pattern}-wave{wave}-{mode}-group64"
            local = digest(path / f"{name}.dxil")
            assert local == programs[role][name + "-final"][-1]
            driver = submitted[local]
            validate(spirvval, driver.with_suffix(".spv"), "--target-env", "vulkan1.3")
            if adapter == "radeon":
                links = re.findall(rf"^name: {driver.stem}\.dxil$([\s\S]*?)^decl_function", log, re.M)
                assert links, driver.name
                for link in links:
                    assert all(f"{kind}_subgroup_size: 64" in link for kind in ("api", "min", "max"))
            all_rows.append((role, adapter, mode, pattern, pci, wave, driver.stem, local, readback_hash))
    assert len(all_rows) == 14
    return all_rows


def formula_psos(formula, spirvval, spirvdis):
    roles = {digest(formula / "shaders" / (role + ".dxil")): role for role in ("control", "head")}
    result = []
    for adapter in ("radeon", "nvidia"):
        seen = set()
        location = formula / "capture" / adapter / "values" / "shader-dumps"
        for driver in sorted(location.glob("*.dxil")):
            local = digest(driver)
            if local not in roles:
                continue
            role = roles[local]
            assert role not in seen
            seen.add(role)
            assembly = validate(spirvdis, driver.with_suffix(".spv"))
            validate(spirvval, driver.with_suffix(".spv"), "--target-env", "vulkan1.3")
            assert sum("OpControlBarrier" in line for line in assembly.splitlines()) == (5 if role == "head" else 4)
            result.append((adapter, role, driver.stem, local, digest(driver.with_suffix(".spv")), "pass"))
        assert seen == {"control", "head"}, (adapter, seen)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("scratch", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--dxc", default="dxc")
    p.add_argument("--dxv", default="dxv")
    p.add_argument("--spirv-val", default="spirv-val")
    p.add_argument("--spirv-dis", default="spirv-dis")
    cfg = p.parse_args()
    cfg.out.mkdir(exist_ok=True)
    reduction = cfg.scratch / "reduction"
    rows, programs = compile_matrix(reduction, cfg.dxv, cfg.dxc)
    write_table(cfg.out / "compile-matrix.tsv", ("program", "base", "base_bytes_or_reason", "base_sha256",
                                                "head", "head_bytes_or_reason", "head_sha256"), rows)
    rows = physical(reduction, programs, cfg.spirv_val)
    write_table(cfg.out / "physical-shaders.tsv", ("role", "adapter", "mode", "pattern", "pci", "wave_lanes",
                                                  "vkd3d_hash", "submitted_dxil_sha256", "readback_sha256"), rows)
    rows = formula_psos(cfg.scratch / "formula", cfg.spirv_val, cfg.spirv_dis)
    write_table(cfg.out / "formula-psos.tsv", ("adapter", "role", "vkd3d_hash", "submitted_dxil_sha256",
                                               "submitted_spirv_sha256", "spirv_val_vulkan1_3"), rows)


if __name__ == "__main__":
    main()
