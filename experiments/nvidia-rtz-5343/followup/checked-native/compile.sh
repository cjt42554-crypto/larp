#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

scratch="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
role="${1:?set head or corrected}"
case "$role" in head|corrected) ;; *) exit 2 ;; esac
export CARGO_TARGET_DIR="$scratch/target-$role"
export CARGO_PROFILE_TEST_DEBUG=0 CARGO_INCREMENTAL=0
cargo_command=(cargo)
if [[ -n "${MIP_RUST_TOOLCHAIN:-}" ]]; then cargo_command+=("+$MIP_RUST_TOOLCHAIN"); fi
options=(--locked -j "${MIP_BUILD_JOBS:-2}" -p larp-shader --lib --no-run --message-format json)
if [[ -n "${MIP_RUST_TARGET:-}" ]]; then options+=(--target "$MIP_RUST_TARGET"); fi

cd "$scratch/source-$role"
"${cargo_command[@]}" test "${options[@]}" > "$scratch/build-$role.json"
exe="$(jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_shader" and .profile.test and .executable!=null) | .executable' "$scratch/build-$role.json")"
printf '%s\n' "$exe" > "$scratch/exe-$role.path"
