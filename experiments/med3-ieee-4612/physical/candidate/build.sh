#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

fixture="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source_repo="${MED3_LARP_REPO:?Set MED3_LARP_REPO to your Larp clone}"
label="${1:?usage: build.sh LABEL REVISION [PATCH]}"
revision="$(git -C "$source_repo" rev-parse "${2:?usage: build.sh LABEL REVISION [PATCH]}^{commit}")"
patch="${3:-}"
run="$fixture/runs/$label"
checkout="$run/checkout"
mkdir -p "$run"
if [[ -n "$patch" ]]; then
    patch="$(realpath "$patch")"
    if [[ "$patch" == *.b64 ]]; then
        base64 --decode "$patch" > "$run/decoded.patch"
        patch="$run/decoded.patch"
        printf '%s  %s\n' 1e45a3b34b82e3680106d7c8bc2fc04803256fbbfe43442d1dfc4c6e2e292b9e "$patch" | sha256sum -c -
    fi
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

if [[ -n "${MED3_MINGW:-}" ]]; then
    export PATH="$(realpath "$MED3_MINGW"):$PATH"
fi
mingw_c="$(command -v x86_64-w64-mingw32-gcc-posix)"
mingw_cxx="$(command -v x86_64-w64-mingw32-g++-posix)"
mingw_ar="$(command -v x86_64-w64-mingw32-ar)"
export CARGO_TARGET_DIR="$run/target"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="$mingw_c"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="${CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS:--Clink-arg=-static -Clink-arg=-luuid}"
if [[ -n "${MED3_SYSROOT:-}" ]]; then
    CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS+=" --sysroot=$(realpath "$MED3_SYSROOT")"
fi
export CC_x86_64_pc_windows_gnu="$mingw_c"
export CXX_x86_64_pc_windows_gnu="$mingw_cxx"
export AR_x86_64_pc_windows_gnu="$mingw_ar"
export CARGO_PROFILE_TEST_DEBUG=0

cd "$checkout"
if ! cargo +1.99.1 test --locked --no-run --target x86_64-pc-windows-gnu -p larp-shader --lib \
    -j "${MED3_JOBS:-2}" --message-format=json > "$run/build.json"; then
    jq -r 'select(.reason == "compiler-message") | .message.rendered' "$run/build.json" >&2
    exit 1
fi
binary="$(jq -r 'select(.reason == "compiler-artifact" and .target.name == "larp_shader" and .profile.test == true and .executable != null) | .executable' "$run/build.json")"
install -m 755 "$binary" "$run/probe.exe"
