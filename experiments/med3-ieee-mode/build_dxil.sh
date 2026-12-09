#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

experiment="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
workspace="$(dirname -- "$experiment")"
run="$experiment/translation"
checkout="$run/checkout"
if [[ ! -d "$checkout" ]]; then
    python3 "$experiment/prepare.py" "${MED3_LARP_REPO:-$workspace/larp}" "$checkout"
fi
cmp -s "$experiment/dxil_probe.rs" "$checkout/crates/larp-shader/src/emit/buffer_tests/gpu/dxil_probe.rs" || \
    cp "$experiment/dxil_probe.rs" "$checkout/crates/larp-shader/src/emit/buffer_tests/gpu/dxil_probe.rs"

mingw="${MED3_MINGW:-$workspace/pipeline/code-review/tooling/mingw/usr/bin}"
sysroot="${MED3_SYSROOT:-$workspace/fma-direct/tooling/sysroot}"
export PATH="${MED3_RUSTUP_BIN:-$HOME/.cargo/bin}:$mingw:$PATH"
export CARGO_TARGET_DIR="$run/target"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="$mingw/x86_64-w64-mingw32-gcc-posix"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="--sysroot=$sysroot -Clink-arg=-static -Clink-arg=-luuid"
export CC_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-gcc-posix"
export CXX_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-g++-posix"
export AR_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-ar"
export CARGO_PROFILE_TEST_DEBUG=0

cd "$checkout"
if ! cargo +1.99.1 test --locked --no-run --target x86_64-pc-windows-gnu -p larp-shader --lib \
    -j "${MED3_JOBS:-2}" --message-format=json > "$run/build.json"; then
    jq -r 'select(.reason == "compiler-message") | .message.rendered' "$run/build.json" >&2
    exit 1
fi
binary="$(jq -r 'select(.reason == "compiler-artifact" and .target.name == "larp_shader" and .profile.test == true and .executable != null) | .executable' "$run/build.json")"
install -m 755 "$binary" "$run/probe.exe"
