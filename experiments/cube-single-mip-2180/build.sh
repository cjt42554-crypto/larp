#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="$(realpath "${1:?provide a repository containing the exact parent and PR commits}")"
toolchain="${CUBE_MIP_RUST_VERSION:-1.99.1}"
dxc="${CUBE_MIP_DXC:-dxc}"

build() {
    local side=$1 commit=$2
    local src="$here/src-$side"
    mkdir "$src"
    git -C "$repo" archive "$commit" | tar -x -C "$src"
    python3 "$here/install_probe.py" "$src"
    (
        cd "$src"
        env CARGO_TARGET_DIR="$here/target-$side" CARGO_PROFILE_TEST_DEBUG=0 \
            cargo "+$toolchain" test --locked --target x86_64-pc-windows-gnu -p larp-shader --lib --no-run
    )
}

build base 0a1635a746cadb8a1ea15ed93be82703ea229801
build pr 203963dfa70f12c572f8b3c379b07d60209b25fb
"$dxc" -T cs_6_6 -E main -O3 -Fo "$here/control.dxil" "$here/control.hlsl"
