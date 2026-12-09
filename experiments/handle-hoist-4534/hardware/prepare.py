"""Copy the PR head and install a compute fixture in an isolated checkout."""

import argparse
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import tarfile


SHA = "cc98dd3e20e52b4d59e089b989d2a3f217254a03"
HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("scratch", type=Path)
    args = parser.parse_args()
    scratch = args.scratch.resolve()
    scratch.mkdir()
    archive = subprocess.check_output(["git", "-C", args.repo, "archive", SHA])
    with tarfile.open(fileobj=BytesIO(archive)) as snapshot:
        snapshot.extractall(scratch, filter="data")
    shader = scratch / "crates/larp-shader/src"
    emit = shader / "emit"
    orig = (HERE / "hoist_audit.rs").read_text()
    store = "        self.store(body, position, total);"
    assert orig.count(store) == 1
    # Group 0 runs no iterations. The other groups write distinct output regions.
    fixture = orig.replace(
        "    group: V,\n", "    group: V,\n    wave: u32,\n"
    ).replace("            group,\n", "            group,\n            wave,\n")
    fixture = fixture.replace(
        store,
        """        let group_start = self.int(body, Bin::Mul, self.group, self.wave * 16);
        let output_index = self.s.m.bin(body, Bin::Add, position, group_start);
        self.store(body, output_index, total);""",
    )
    (emit / "hoist_audit.rs").write_text(fixture)
    original_index = """            let index = if divergent {
                lane_slot
            } else {
                self.uniform_slot(block)
            };"""
    assert orig.count(original_index) == 1
    region = orig.replace(original_index, "            let index = parity;")
    (emit / "hoist_region.rs").write_text(region)
    mod = emit / "mod.rs"
    mod.write_text(
        mod.read_text()
        + "\n#[doc(hidden)]\npub mod hoist_audit;\n#[doc(hidden)]\npub mod hoist_region;\n"
    )
    (shader / "bin").mkdir(exist_ok=True)
    (shader / "bin/hoist-gpu-emit.rs").write_text(
        """fn main() {
    if std::env::var_os("HOIST_AUDIT_REGION").is_some() {
        larp_shader::emit::hoist_region::capture();
    } else {
        larp_shader::emit::hoist_audit::capture();
    }
}
"""
    )
    buffer_tests = emit / "buffer_tests.rs"
    code = buffer_tests.read_text()
    assert code.count("mod gpu {") == 1
    test_path = json.dumps((emit / "hoist_gpu.rs").as_posix(), ensure_ascii=False)
    buffer_tests.write_text(
        code.replace("mod gpu {", f"mod gpu {{\n    #[path = {test_path}]\n    mod hoist_gpu;")
    )
    shutil.copyfile(HERE / "hoist_gpu.rs", emit / "hoist_gpu.rs")


if __name__ == "__main__":
    main()
