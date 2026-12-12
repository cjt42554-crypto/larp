#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
kit="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "${1:?local Git repository}" && pwd)"
mkdir -- "${2:?fresh output directory}"
out="$(realpath -e "$2")"
: "${CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER:?configure MinGW linker}"
: "${PLANNER_WINEPREFIX:?use a dedicated Wine prefix}"
export WINEPREFIX
WINEPREFIX="$(realpath -e "$PLANNER_WINEPREFIX")"
export WINEDEBUG=-all WINEDLLOVERRIDES='mscoree=d;mshtml=d' VK_DRIVER_FILES="$out/no-vulkan.json"
export CARGO_TARGET_DIR="$out/target" CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
python3 -B "$kit/prepare-host.py" "$repo" "$out/head"
(
    cd "$out/head"
    if [[ "${PLANNER_PROFILE:-test}" == release ]]; then
        export CARGO_PROFILE_RELEASE_DEBUG=0
        args=(test --release)
    else
        args=(--config 'profile.test.package.larp-gpu.opt-level=3' test)
    fi
    cargo "${args[@]}" --locked -j 3 \
        --target x86_64-pc-windows-gnu --lib -p larp-gpu --no-run --message-format=json
) >"$out/build.jsonl"
exe="$(jq -er 'select(.reason == "compiler-artifact" and .target.name == "larp_gpu" and .profile.test) | .executable' "$out/build.jsonl")"
cpu=()
if [[ -n "${PLANNER_CPU:-}" ]];then cpu=(taskset -c "$PLANNER_CPU");fi
(
    cd "$out"
    timeout --kill-after=10s 150s "${cpu[@]}" xvfb-run -a "${PLANNER_WINE:-wine}" "$exe" \
        --ignored --test-threads=1 --nocapture --exact \
        host::sendprep::planner_probe::paired_host_list_preparation
) >"$out/host.log" 2>&1 || { tail -16 "$out/host.log";exit 1; }
python3 -B "$kit/check-host.py" "$out/host.log" "$out/tables"
