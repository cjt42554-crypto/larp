#!/usr/bin/env bash
set -euo pipefail
export GIT_NO_LAZY_FETCH=1
kit="$(cd "$(dirname "$0")" && pwd)"
repo="$(realpath -e "${1:?LARP Git repository}")"
out="$(realpath -m "${2:?new output directory}")"
shift 2
mkdir "$out"
: "${MANIFEST_WINEPREFIX:?use an initialized disposable Wine prefix}"
export WINEPREFIX="$MANIFEST_WINEPREFIX" WINEDEBUG=-all WINEDLLOVERRIDES='mscoree=d;mshtml=d'
export CARGO_TARGET_DIR="$out/target" CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0
export XDG_CACHE_HOME="$out/cache" TMPDIR="$out/tmp" VK_DRIVER_FILES="$out/no-device.json"
mkdir "$TMPDIR" "$XDG_CACHE_HOME"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
if [[ $# == 0 ]];then set -- main 6192 6194 5928 5926 5983 combined-v1 combined-v2;fi
echo -e 'arm\tpin\tformat\tmanifest_sha256\twith_test_sha256' >"$out/inputs.tsv"
for arm in "$@";do
    script=prepare.py
    if [[ "$arm" == combined-v1 || "$arm" == combined-v2 ]];then script=mixed.py;fi
    python3 -B "$kit/$script" "$repo" "$out/$arm" "$arm" |tee -a "$out/inputs.tsv"
    python3 -B "$kit/driver.py" "$out/$arm" >"$out/$arm.hashes"
    cd "$out/$arm"
    find crates -type f \( -name '*.rs' -o -name 'Cargo.toml' \) -exec touch {} +
    cargo test --locked --offline --lib -p larp-gpu -j 3 --target x86_64-pc-windows-gnu --no-run --message-format=json >"$out/$arm.jsonl" 2>"$out/$arm.build" || {
        tail -5 "$out/$arm.build"
        jq -r 'select(.reason=="compiler-message" and .message.level=="error")|.message.rendered' "$out/$arm.jsonl"|head -24
        exit 1
    }
    exe=$(jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_gpu" and .profile.test and .fresh==false)|.executable' "$out/$arm.jsonl")
    cp "$exe" "$out/$arm.exe"
    timeout --kill-after=6 180 xvfb-run -a "${MANIFEST_WINE:-wine}" "$out/$arm.exe" --test-threads=1 --nocapture pipeline::manifest::tests:: pipeline::blobs::tests::the_disk_lookup_is_independent_of_a_warm_manifest_miss >"$out/$arm.log" 2>&1||{ tail -12 "$out/$arm.log"; exit 1; }
    test "$(grep -c '^DISK' "$out/$arm.log")" = 12
    grep -q 'compare_runtime_knobs_with_one_warm_entry' "$out/$arm.log"
    test "$(grep -c '^ROW' "$out/$arm.log")" = 39
    grep '^test result:' "$out/$arm.log"
done
