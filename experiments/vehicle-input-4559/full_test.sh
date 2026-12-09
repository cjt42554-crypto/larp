#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the actual combined HLE test target, then run only the selected CPU tests.
set -euo pipefail

audit="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
workspace="$(dirname -- "$audit")"
run="$audit/native"
checkout="$run/source"
tree="$(cat "$audit/meta/merge-3247-3173.txt")"
test "$tree" = 684dd7e695f14b1c621299885e196d5af803e23e
if [[ ! -d "$checkout" ]]; then
    mkdir -p "$checkout"
    git -C "$audit/full-history" archive "$tree" | tar -xf - -C "$checkout"
    git -C "$checkout" apply "$audit/integration/integration.patch"
fi

tooling="$workspace/pipeline/code-review/tooling"
mingw="${INPUT_AUDIT_MINGW:-$tooling/mingw/usr/bin}"
sysroot="${INPUT_AUDIT_SYSROOT:-$workspace/fma-direct/tooling/sysroot}"
wine="${INPUT_AUDIT_WINE:-$HOME/.local/share/gta6-test/GE-Proton11-16-x86_64/files/bin/wine}"
export PATH="${INPUT_AUDIT_RUSTUP_BIN:-$HOME/.cargo/bin}:$mingw:$PATH"
export CARGO_TARGET_DIR="$run/target"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="$mingw/x86_64-w64-mingw32-gcc-posix"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="--sysroot=$sysroot -Clink-arg=-static -Clink-arg=-luuid"
export CC_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-gcc-posix"
export CXX_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-g++-posix"
export AR_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-ar"
export CARGO_PROFILE_TEST_DEBUG=0

cd "$checkout"
if ! cargo +1.99.1 test --locked --no-run --target x86_64-pc-windows-gnu -p larp-hle --lib \
    -j "${INPUT_AUDIT_JOBS:-2}" --message-format=json > "$run/build.json"; then
    jq -r 'select(.reason == "compiler-message" and .message.level == "error") | .message.rendered' \
        "$run/build.json" >&2
    exit 1
fi
binary="$(jq -r 'select(.reason == "compiler-artifact" and .target.name == "larp_hle" and .profile.test and .executable != null) | .executable' "$run/build.json")"

export WINEPREFIX="${INPUT_AUDIT_WINEPREFIX:-$tooling/prefix}"
export WINEDEBUG=-all
export WINEDLLOVERRIDES='mscoree=d;mshtml=d'
export VK_DRIVER_FILES=/usr/share/vulkan/icd.d/lvp_icd.json
unset DISPLAY WAYLAND_DISPLAY
cd "$run"
"$wine" "$binary" gameinput --test-threads=1 | tee input-tests.log
"$wine" "$binary" resolve_hud_state_handles_unknown_table_and_uninstalled_hook --test-threads=1 | tee hud-test.log
