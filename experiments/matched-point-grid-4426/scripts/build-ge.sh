#!/usr/bin/env bash
set -euo pipefail

source_root="$(realpath "${1:?usage: build-ge.sh SOURCE_ROOT TARGET_ROOT VARIANT}")"
target="$(realpath -m "${2:?build output root}")"
variant="${3:?source variant}"
case "$variant" in parent|original|revised) ;; *) exit 1 ;; esac
mkdir -p "$target/$variant"
export CARGO_TARGET_DIR="$target/$variant"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="${CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER:-x86_64-w64-mingw32-gcc-posix}"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="${CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS:--Clink-arg=-static -Clink-arg=-luuid}"
export CC_x86_64_pc_windows_gnu="${CC_x86_64_pc_windows_gnu:-$CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER}"
export CXX_x86_64_pc_windows_gnu="${CXX_x86_64_pc_windows_gnu:-x86_64-w64-mingw32-g++-posix}"
export AR_x86_64_pc_windows_gnu="${AR_x86_64_pc_windows_gnu:-x86_64-w64-mingw32-ar}"
export CARGO_PROFILE_TEST_DEBUG=0
cd -- "$source_root/$variant"
cargo +1.99.1 test --locked --target x86_64-pc-windows-gnu -p larp-shader --lib --no-run \
    --message-format=json > "$target/$variant/build.json"
jq -r 'select(.reason=="compiler-artifact" and .target.name=="larp_shader" and .profile.test and .executable).executable' \
    "$target/$variant/build.json" > "$target/$variant/executable"
test -s "$target/$variant/executable"
