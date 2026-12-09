#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="$(realpath "${1:?usage: build.sh LARP_REPOSITORY SCRATCH_DIR}")"
mkdir -p "${2:?specify a scratch directory}"
scratch="$(realpath "$2")"
mingw="${MED3_MINGW:?set to the MinGW-w64 POSIX bin directory}"
sysroot="${MED3_SYSROOT:?set to a Rust 1.99.1 Windows GNU sysroot}"
export PATH="$mingw:$PATH"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="$mingw/x86_64-w64-mingw32-gcc-posix"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="--sysroot=$sysroot -Clink-arg=-static -Clink-arg=-luuid"
export CC_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-gcc-posix"
export AR_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-ar"
export CARGO_PROFILE_TEST_DEBUG=0 CARGO_INCREMENTAL=0

for side in base optimized; do
    case "$side" in
        base) revision=9e67deae61b30935407fdf248085f8a98af71c78 ;;
        optimized) revision=d2a832c2823b5bc3e89e78c1a4511b95309e3ef5 ;;
    esac
    out="$scratch/$side"
    source="$out/checkout"
    mkdir -p "$out"
    mkdir "$source"
    git -C "$repo" archive "$revision" | tar -x -C "$source"
    printf '%s\n' "$revision" > "$out/revision"
    (
        cd "$source"
        sha256sum crates/larp-shader/src/emit/{lower.rs,bitcode.rs,bitcode/opt.rs,bitcode/pairs.rs}
    ) > "$out/production.sha256"
    gpu="crates/larp-shader/src/emit/buffer_tests/gpu"
    install -D -m 644 "$here/fixtures/med3_timing.rs" "$source/$gpu/med3_timing.rs"
    install -D -m 644 "$here/fixtures/med3_mode_probe.rs" "$source/$gpu/med3_mode_probe.rs"
    python3 - "$source/crates/larp-shader/src/emit/buffer_tests.rs" <<'PY'
from pathlib import Path
import sys

fixture = Path(sys.argv[1])
text = fixture.read_text()
assert text.count('mod gpu {') == 1
fixture.write_text(text.replace('mod gpu {', 'mod gpu {\n    mod med3_timing;\n    mod med3_mode_probe;', 1))
PY
    export CARGO_TARGET_DIR="$out/target"
    (
        cd "$source"
        cargo +1.99.1 test --locked -j 2 --target x86_64-pc-windows-gnu -p larp-shader --lib \
            --no-run --message-format=json > "$out/build.jsonl"
    )
    jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_shader" and .executable!=null) | .executable' \
        "$out/build.jsonl" > "$out/test-exe.path"
done

cp "$here/inputs/"{programs,vectors}.tsv "$scratch/"
python3 "$here/fixtures/kernels.py" "$scratch/guest" --clang "${MED3_CLANG:-clang-21}"
