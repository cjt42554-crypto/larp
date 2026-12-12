#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "${1:?local larp Git repository}" && pwd)"
mkdir -- "${2:?new output directory}"
out="$(realpath -e "$2")"
role="${3:-direct}"
pin=6bf24d1fb2da9621ddd9af4710727e5f2d2781ae
bench=no
case "$role" in
    baseline|planner|identity|both)
        mkdir "$out/head"
        git -C "$repo" archive "$pin" | tar -xf - -C "$out/head"
        if [[ $role == planner || $role == both ]]; then
            git -C "$out/head" apply --whitespace=error-all "$bundle/combined.patch"
        fi
        if [[ $role == identity || $role == both ]]; then
            git -C "$out/head" apply --whitespace=error-all "$bundle/identity/queue-method-identity.patch"
        fi ;;
    direct|batch|guard|select)
        python3 -B "$bundle/$role/assemble.py" "$repo" "$out/head"
        bench=yes ;;
    *) printf 'Unknown variant %s\n' "$role" >&2; exit 1 ;;
esac
: "${CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER:?configure MinGW linker}"
: "${PLANNER_WINEPREFIX:?configure a private Wine prefix}"
export WINEPREFIX
WINEPREFIX="$(realpath -e "$PLANNER_WINEPREFIX")"
export WINEDEBUG=-all WINEDLLOVERRIDES='mscoree=d;mshtml=d'
export CARGO_TARGET_DIR="$out/target" CARGO_INCREMENTAL=0 CARGO_PROFILE_RELEASE_DEBUG=0
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
(
    cd "$out/head"
    cargo test --locked --release -j 3 --target x86_64-pc-windows-gnu -p larp-gpu --lib --no-run --message-format=json
) >"$out/compile.jsonl"
exe="$(jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_gpu" and .profile.test and
    .profile.debug_assertions==false and .profile.opt_level=="3" and .fresh==false) | .executable' "$out/compile.jsonl")"
test -x "$exe" || test -s "$exe"
printf '%s\n' "$exe" >"$out/test-binary"
(cd "$(dirname "$exe")" && sha256sum "$(basename "$exe")") >"$out/binary.sha256"
pin_to=()
if [[ -n "${PLANNER_CPU:-}" ]];then pin_to=(taskset -c "$PLANNER_CPU");fi
export VK_DRIVER_FILES="$out/no-gpu.json"
unset VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
args=(host::sendprep::tests:: host::late_signal_tests:: host::lazy_touch_and_submit_tests::
      host::pix_test_support:: host::preparing_tests:: queue::tests::
      legacy_windows_blobs_are_ignored_and_incomplete_identity_reuses_only_memory)
if [[ $bench == yes ]];then
    args=(--ignored --exact host::sendprep::planner_probe::paired_host_list_preparation)
fi
status=0
(
    cd "$out"
    timeout --kill-after=8 180 "${pin_to[@]}" xvfb-run -a "${PLANNER_WINE:-wine}" "$exe" \
        --test-threads=1 --nocapture "${args[@]}"
) > "$out/result.log" 2>&1 || status=$?
if [[ $bench == yes && $status == 0 ]];then
    python3 -B "$bundle/$role/analyze.py" "$out/result.log" "$out/tables"
elif [[ $status == 0 ]];then
    passed=26
    if [[ $role == planner || $role == both ]];then passed=28;fi
    grep -F "test result: ok. $passed passed; 0 failed; 1 ignored;" "$out/result.log"
elif [[ $status == 101 && ( $role == baseline || $role == planner ) ]];then
    grep -F 'queue::tests::suspend_and_resume_are_in_the_newer_table' "$out/result.log"
    grep -F 'queue.rs:1484:' "$out/result.log"
    grep -E '^test result: FAILED\. (25|27) passed; 1 failed; 1 ignored;' "$out/result.log"
    echo 'Original queue::resume address assertion reproduced.' >&2
    exit 101
else
    tail -16 "$out/result.log"
    exit 1
fi
