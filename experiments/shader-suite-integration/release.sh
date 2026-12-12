#!/usr/bin/env bash
# Exercise each opt-in benchmark independently, with the repository's release profile.
set -euo pipefail
out=$(realpath -e "$1")
action=$2
shift 2
export CARGO_TARGET_DIR="$out/release-target" CARGO_INCREMENTAL=0 TMPDIR="$out/release-tmp"
mkdir -p "$TMPDIR"
if [[ "$action" == build ]];then
    for arm in "$@";do
        cd "$out/$arm"
        find crates/larp-shader -name '*.rs' -exec touch {} +
        file="$out/release-$arm"
        cargo test --release --locked --offline --target x86_64-pc-windows-gnu --lib -p larp-shader --no-run \
            --message-format=json -j 3 >"$file.jsonl" 2>"$file.build" || {
            tail -6 "$file.build"
            jq -r 'select(.reason=="compiler-message" and .message.level=="error")|.message.rendered' "$file.jsonl" |head -19
            exit 1
        }
        exe=$(jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_shader" and .profile.test and .fresh==false)|.executable' "$file.jsonl")
        cp "$exe" "$file.exe"
        sha256sum "$file.exe"
    done
    exit 0
fi
[[ "$action" == run ]]
export WINEPREFIX="$CHECK_PREFIX" WINEDEBUG=-all WINEDLLOVERRIDES='mscoree=d;mshtml=d'
export VK_DRIVER_FILES="$out/no-gpu.json" XDG_CACHE_HOME="$out/release-cache"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
cd "$out"
for arm in "$@";do
    log="$out/release-$arm.log"
    timeout --kill-after=12 700 xvfb-run -a "$CHECK_WINE" "$out/release-$arm.exe" --test-threads=1 --ignored --nocapture \
        --exact emit::bitcode::opt::tests::benchmark_bitcode_opt_and_write \
        emit::container::tests::benchmark_container_md5_hash \
        emit::lower::halves::tests::benchmark_readers_indexed_halves_and_computed_with \
        gfx10::tests::benchmark_decode_and_ir_build >"$log" 2>&1 || {
        tail -12 "$log"
        exit 1
    }
    grep -Fq 'test result: ok. 4 passed; 0 failed;' "$log"
    grep -E '50-module blake3=|test result:' "$log"
done
