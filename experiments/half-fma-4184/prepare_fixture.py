#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Install one experimental variant in a separate clean checkout."""
import argparse
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent
BASE = "9135afc812c1e42a41f1f9ef49b0fd6ad336aa4a"
PATCHES = {
    "baseline": None,
    "compact": "compact.patch",
    "parallel": "parallel.patch",
    "native": "native-pr3656.patch",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("variant", choices=PATCHES)
    args = parser.parse_args()
    checkout = args.checkout.resolve()

    def git(*params):
        return subprocess.run(["git", *params], cwd=checkout, check=True, capture_output=True, text=True).stdout.strip()

    if git("rev-parse", "HEAD") != BASE:
        parser.error(f"checkout must be at {BASE}")
    if git("status", "--porcelain", "--", "crates/larp-shader"):
        parser.error("use a clean shader crate in a disposable checkout")

    path = checkout / "crates/larp-shader/src/emit/buffer_tests.rs"
    source = path.read_text()
    anchor = "mod gpu {"
    if source.count(anchor) != 1:
        parser.error("unexpected GPU test module layout")
    enable = "fn fma_enable_native_half(_host: &Host) -> bool { false }"
    if args.variant == "native":
        enable = """fn fma_enable_native_half(host: &Host) -> bool {
        let mut caps = D3D12_FEATURE_DATA_D3D12_OPTIONS4::default();
        unsafe {
            host.device.CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS4, (&raw mut caps).cast(), size_of_val(&caps) as u32,
            ).expect("query native FP16 support");
        }
        assert!(caps.Native16BitShaderOpsSupported.as_bool());
        super::super::set_host_uses_native_f16(true);
        true
    }"""
    patch = PATCHES[args.variant]
    if patch:
        git("apply", "--check", str(ROOT / patch))
        git("apply", str(ROOT / patch))
    fixture = json.dumps(str(ROOT / "half_fma_direct.rs"), ensure_ascii=False)
    path.write_text(source.replace(anchor, f"{anchor}\n    #[path = {fixture}]\n    mod half_fma_direct;\n    {enable}", 1))


if __name__ == "__main__":
    main()
