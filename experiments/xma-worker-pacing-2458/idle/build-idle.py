#!/usr/bin/env python3
"""Produce two binaries with the same phase counters, differing only in the worker patch."""
import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def replace(code, src, dst):
    assert code.count(src) == 1
    return code.replace(src, dst)


def build(args):
    loader = importlib.util.spec_from_file_location("xma_build", args.kit / "build.py")
    b = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(b)
    assert b.ARMS["head"] == "3535caa608a11ef59cd2a14df3d3b118c0566f84"
    plain = b.prepare
    patch = HERE / "xma-idle-only-inactive.patch"
    output = args.out
    args.latency = False
    for role in ("current", "inactive"):
        args.out = output / role
        args.out.mkdir(parents=True, exist_ok=True)
        receipt = {}

        def prepare(work, latency):
            source = work / b.AUDIO
            receipt["unpatched_source"] = digest(source)
            if role == "inactive":
                subprocess.run(["git", "-C", work, "apply", "--whitespace=error-all", patch], check=True)
            receipt["experimental_source"] = digest(source)
            harness, source_hash = plain(work, latency)
            probe = source.with_name("xma_parallel_probe.rs")
            extra = (HERE / "switches.rs").read_text()
            s = probe.read_text()
            s = replace(s, "    let before = metrics::memory();",
                        '    #[cfg(target_os = "linux")]\n    let switches_before = switches::snapshot();\n'
                        "    let before = metrics::memory();")
            s = replace(s, "    let after = metrics::memory();",
                        '    let after = metrics::memory();\n    #[cfg(target_os = "linux")]\n'
                        "    switches::report(switches_before);")
            s += '\n#[cfg(target_os = "linux")]\nmod switches {\n' + extra + "\n}\n"
            probe.write_text(s)
            receipt["final_probe"] = digest(probe)
            return harness, source_hash

        b.prepare = prepare
        b.build(args, "head")
        file = args.out / f"head-plain-{args.target or 'host'}.json"
        data = json.loads(file.read_text())
        assert data.pop("upstream_audio_sha256") == receipt["experimental_source"]
        data.update(upstream_audio_sha256=receipt["unpatched_source"],
                    compiled_audio_sha256=receipt["experimental_source"],
                    compiled_probe_sha256=receipt["final_probe"],
                    idle_role=role, switch_source_sha256=digest(HERE / "switches.rs"),
                    idle_patch_sha256=digest(patch), builder_sha256=digest(Path(__file__)))
        file.write_text(json.dumps(data, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=lambda s: Path(s).resolve())
    parser.add_argument("repo", type=lambda s: Path(s).resolve())
    parser.add_argument("out", type=lambda s: Path(s).resolve())
    parser.add_argument("--target")
    parser.add_argument("--toolchain", default="1.100.1")
    parser.add_argument("--offline", action="store_true")
    build(parser.parse_args())
