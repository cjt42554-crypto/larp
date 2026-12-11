#!/usr/bin/env bash
set -euo pipefail
study="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
work="$(realpath "$study/../..")"
variant="${1:?expected diagnostics or default}"
case "$variant" in
    diagnostics) flags=(--features diagnostics); source=src ;;
    witness) flags=(--features diagnostics); source=src-witness ;;
    default) flags=(); source=src ;;
    *) exit 2 ;;
esac
mingw="${FP16_TEST_MINGW:-$work/pipeline/code-review/tooling/mingw/usr/bin}"
sysroot="${FP16_TEST_SYSROOT:-$work/fma-direct/tooling/sysroot}"
export PATH="$HOME/.cargo/bin:$mingw:$PATH"
export CARGO_TARGET_DIR="${FP16_TARGET_ROOT:-$study/../fp16-runtime-counters}/target-$variant"
export CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="$mingw/x86_64-w64-mingw32-gcc-posix"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="--sysroot=$sysroot -Clink-arg=-static -Clink-arg=-luuid"
export CC_x86_64_pc_windows_gnu="$CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER"
export CXX_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-g++-posix"
export AR_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-ar"
cd "$study/$source"
cargo +1.99.1 test --locked --offline -j 2 --target x86_64-pc-windows-gnu \
    -p larp-shader --lib --no-run "${flags[@]}" --message-format=json > "$study/build-emitter-$variant.jsonl"
jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_shader" and .executable!=null) | .executable' \
    "$study/build-emitter-$variant.jsonl" > "$study/exe-emitter-$variant.txt"
