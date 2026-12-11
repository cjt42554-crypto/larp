#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

scratch="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
scratch="$(realpath -e -- "${FP16_ARM_WORK:-$scratch}")"
role="${1:?set full or boundary}"
case "$role" in full|boundary) ;; *) exit 2 ;; esac
export CARGO_TARGET_DIR="${FP16_ARM_TARGET_DIR:-$scratch/target-$role}"
export CARGO_PROFILE_TEST_DEBUG=0 CARGO_INCREMENTAL=0
cargo_command=(cargo)
if [[ -n "${FP16_ARM_RUST_TOOLCHAIN:-}" ]]; then cargo_command+=("+$FP16_ARM_RUST_TOOLCHAIN"); fi
options=(--locked -j "${FP16_ARM_BUILD_JOBS:-2}" -p larp-shader --lib --no-run --message-format json)
if [[ -n "${FP16_ARM_RUST_TARGET:-}" ]]; then options+=(--target "$FP16_ARM_RUST_TARGET"); fi

# A shared target may still track the first archive's source paths and mtime.
for archive in "$scratch"/oracle-{full,boundary}; do
    if [[ -d "$archive" ]]; then touch "$archive/crates/larp-shader/src/emit/lower.rs"; fi
done
cd "$scratch/oracle-$role"
"${cargo_command[@]}" test "${options[@]}" > "$scratch/build-$role.json"
exe="$(jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_shader" and .profile.test and .executable!=null) | .executable' "$scratch/build-$role.json")"
mkdir -p "$scratch/executables"
cp "$exe" "$scratch/executables/oracle-$role.exe"
