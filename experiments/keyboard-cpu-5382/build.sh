#!/usr/bin/env bash
set -euo pipefail
kit="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
src="$(realpath -- "${1:?path to a disposable source archive}")"
out="$(realpath -m -- "${2:?output path}")"
rev="${3:?source revision}"
[[ -d "$src" && -f "$src/Cargo.toml" && ! -e "$out" ]]
toolchain="${KEYBOARD_RUST_TOOLCHAIN:?Rust toolchain with Windows GNU standard library}"
mingw="${KEYBOARD_MINGW_BIN:?MinGW-w64 POSIX bin directory}"
export DXC="${DXC:?Linux DXC binary}"
python3 "$kit/prepare.py" "$src"
mkdir -p -- "$out"/{tmp,bin}
export PATH="$toolchain/bin:$mingw:$PATH"
export RUSTC="$toolchain/bin/rustc" RUSTDOC="$toolchain/bin/rustdoc"
export CARGO_TARGET_DIR="$out/target" TMPDIR="$out/tmp"
export CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0 CARGO_PROFILE_TEST_OPT_LEVEL=2
export CARGO_PROFILE_TEST_LTO=false CARGO_PROFILE_TEST_DEBUG_ASSERTIONS=false
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="$mingw/x86_64-w64-mingw32-gcc-posix"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
export CC_x86_64_pc_windows_gnu="$CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER"
export CXX_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-g++-posix"
export AR_x86_64_pc_windows_gnu="$mingw/x86_64-w64-mingw32-ar"
export KEYBOARD_CPU_REVISION="$rev"
for dll in libstdc++-6.dll libgcc_s_seh-1.dll libwinpthread-1.dll; do
    runtime="$("$CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER" -print-file-name="$dll")"
    [[ -f "$runtime" ]]
    ln -s -- "$(realpath -- "$runtime")" "$out/bin/$dll"
done
"$RUSTC" --version
if ! "$toolchain/bin/cargo" test --locked --offline -j "${KEYBOARD_CARGO_JOBS:-3}" \
    --manifest-path "$src/Cargo.toml" --target x86_64-pc-windows-gnu \
    -p larp-hle --lib --no-run --message-format=json >"$out/build.jsonl"; then
    jq -r 'select(.reason == "compiler-message" and .message.level == "error") | .message.rendered' "$out/build.jsonl" >&2
    exit 1
fi
artifact="$(jq -er 'select(.reason == "compiler-artifact" and .target.name == "larp_hle" and .profile.test) | .executable' "$out/build.jsonl")"
cp -- "$artifact" "$out/bin/witness.exe"
"$toolchain/bin/cargo" clean --manifest-path "$src/Cargo.toml" --target-dir "$CARGO_TARGET_DIR"
