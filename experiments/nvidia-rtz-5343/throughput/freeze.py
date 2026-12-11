#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Collect text evidence from a completed replay and its source checkout."""
import argparse
import re
import shutil
import subprocess
from pathlib import Path

from analyze import HERE, PROFILES, sha, table, write_table
from prepare import HEAD


def freeze(repo, work, data):
    data.mkdir(parents=True, exist_ok=True)
    for name in ("devices", "summary", "shaders", "correctness"):
        shutil.copyfile(work / f"{name}.tsv", data / f"{name}.tsv")

    devices = table(data / "devices.tsv")
    shaders = table(data / "shaders.tsv")
    native = []
    for gpu, guest, host, pci, driver in PROFILES:
        profile = next(row for row in devices if (row["gpu"], row["guest_wave"]) == (gpu, str(guest)))
        assert profile["pci"] == pci and profile["driver"] == driver and profile["validated_host_wave"] == str(host)
        out = work / "capture" / gpu / str(guest)
        dest = data / "timing" / f"{gpu}-{guest}"
        dest.mkdir(parents=True, exist_ok=True)
        for name in ("pairs.tsv", "readbacks.tsv"):
            shutil.copyfile(out / "time" / name, dest / name)
        if gpu != "radeon":
            continue
        log = (out / "audit/device.log").read_text(errors="replace")
        for shader in shaders:
            if (shader["gpu"], shader["guest_wave"], shader["switch"]) != (gpu, str(guest), "off"):
                continue
            name = shader["vkd3d_shader"] + ".dxil"
            sections = re.findall(rf"^name: {re.escape(name)}\n(.*?)(?=^shader:|\Z)", log, re.M | re.S)
            assert sections, name
            fields = {}
            for field in ("workgroup_size", "api_subgroup_size", "min_subgroup_size", "max_subgroup_size"):
                value, = {m for s in sections for m in re.findall(rf"^{field}: (.+)$", s, re.M)}
                fields[field] = value
            native.append(dict(
                gpu=gpu, guest_wave=guest, operation=shader["operation"], kind=shader["kind"], shader=name,
                dxil_sha256=shader["dxil_sha256"], occurrences=len(sections), **fields,
            ))
    write_table(data / "radv-subgroups.tsv", native)

    archive = work / "source-head"
    source = []
    for name in ("emit/lower.rs", "lib.rs", "emit/buffer_tests.rs"):
        path = f"crates/larp-shader/src/{name}"
        original = subprocess.check_output(["git", "-C", repo, "show", f"{HEAD}:{path}"])
        compiled = (archive / path).read_bytes()
        if name == "emit/buffer_tests.rs":
            assert compiled == original.replace(b"mod gpu {\n", b"mod gpu {\n    mod rtz_wave;\n")
        else:
            assert compiled == original
        source.append(dict(path=path, commit=HEAD, pr_sha256=sha(original), compile_sha256=sha(compiled)))
    name = "rtz_wave.rs"
    fixture = archive / "crates/larp-shader/src/emit/buffer_tests/gpu" / name
    assert fixture.read_bytes() == (HERE / name).read_bytes()
    source.append(dict(path=name, commit="local test fixture", pr_sha256="", compile_sha256=sha(fixture.read_bytes())))
    write_table(data / "sources.tsv", source)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    freeze(args.repo.resolve(), args.work_dir.resolve(), args.output.resolve())
