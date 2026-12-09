#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

fixture="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
workspace="$(dirname -- "$fixture")"
source_repo="${MED3_LARP_REPO:-$workspace/larp}"
label="${1:?usage: build.sh LABEL REVISION [PATCH]}"
revision="$(git -C "$source_repo" rev-parse "${2:?usage: build.sh LABEL REVISION [PATCH]}^{commit}")"
patch="${3:-}"
run="$fixture/runs/$label"
checkout="$run/checkout"
mkdir -p "$run"
if [[ -n "$patch" ]]; then
    patch="$(realpath "$patch")"
    read -r patch_sha _ < <(sha256sum "$patch")
else
    patch_sha=none
fi

if [[ ! -d "$checkout" ]]; then
    mkdir "$checkout"
    git -C "$source_repo" archive "$revision" | tar -xf - -C "$checkout"
    if [[ -n "$patch" ]]; then git -C "$checkout" apply "$patch"; fi
    python3 - "$checkout/crates/larp-shader/src/emit/buffer_tests.rs" <<'PY'
from pathlib import Path
import sys

p = Path(sys.argv[1])
source = p.read_text()
anchor = "mod gpu {"
assert source.count(anchor) == 1
p.write_text(source.replace(anchor, anchor + "\n    mod med3_mode_probe;", 1))
PY
    printf '%s\t%s\n' "$revision" "$patch_sha" > "$run/snapshot.tsv"
else
    diff -q "$run/snapshot.tsv" <(printf '%s\t%s\n' "$revision" "$patch_sha")
fi
install -D -m 644 "$fixture/probe.rs" "$checkout/crates/larp-shader/src/emit/buffer_tests/gpu/med3_mode_probe.rs"
install -m 644 "$fixture/inputs/"{programs,vectors}.tsv "$run/"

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
