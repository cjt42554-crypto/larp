#!/usr/bin/env bash
# Build two clean trial merges and an isolated two-line compatibility patch.
set -euo pipefail
export GIT_NO_LAZY_FETCH=1
root=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "${1:?local repository}")
out=$(realpath -m "${2:?new output directory}")
mkdir "$out"
export WINEPREFIX="${MANIFEST_WINEPREFIX:?choose an isolated initialized prefix}"
export WINEDEBUG=-all WINEDLLOVERRIDES='mscoree=d;mshtml=d' VK_DRIVER_FILES="$out/no-device.json"
export CARGO_TARGET_DIR="$out/target" CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0
export XDG_CACHE_HOME="$out/cache" TMPDIR="$out/tmp" RUST_BACKTRACE=0
mkdir "$TMPDIR" "$XDG_CACHE_HOME"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
v2=033221e4deef244b90663011620250c23b8f1e83
arena=2c455ccada7851e2b0cd8fd090f9874c0c228eb2
alias=4b92c07c467209639a1ffe6aa80d15fd2bcb66fe
file=crates/larp-gpu/src/pipeline/manifest.rs

for arm in arena patched alias;do
    pin=$arena
    if [[ $arm == alias ]];then pin=$alias;fi
    tree=$(git -C "$repo" merge-tree --write-tree "$v2" "$pin")
    echo "$arm $tree"
    mkdir "$out/$arm"
    git -C "$repo" archive "$tree" | tar -xf - -C "$out/$arm"
    cd "$out/$arm"
    if [[ $arm == patched ]];then git apply --whitespace=error-all "$root/arena-scope.patch";fi
    sha256sum "$file"
    find crates -type f \( -name '*.rs' -o -name 'Cargo.toml' \) -exec touch {} +
    result=0
    cargo test --locked --offline --target x86_64-pc-windows-gnu --lib -p larp-gpu -j 3 --no-run --message-format=json >"$out/$arm.jsonl" 2>"$out/$arm.build" || result=$?
    if [[ $result != 0 ]];then
        jq -r 'select(.reason=="compiler-message" and .message.level=="error")|.message.rendered' "$out/$arm.jsonl" >"$out/$arm.errors"
        head -24 "$out/$arm.errors"
        if [[ $arm != arena || "$result" != 101 ]];then tail -9 "$out/$arm.build";exit 1;fi
        grep -q 'name(1), name(2)' "$out/$arm.errors"
        grep -q 'Some(&name(2))' "$out/$arm.errors"
        test "$(grep -c '^error\[E0308\]' "$out/$arm.errors")" = 2
        test "$(grep -c '^error' "$out/$arm.errors")" = 2
        continue
    fi
    [[ "$arm" != arena ]]
    exe=$(jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_gpu" and .profile.test and .fresh==false)|.executable' "$out/$arm.jsonl")
    cp "$exe" "$out/$arm.exe"
    timeout --kill-after=5 180 xvfb-run -a "${MANIFEST_WINE:-wine}" "$out/$arm.exe" --test-threads=1 --nocapture pipeline::manifest::tests:: >"$out/$arm.log" 2>&1||{ tail -16 "$out/$arm.log";exit 1; }
    grep -Eq '^test result: ok\. [1-9][0-9]* passed; 0 failed;' "$out/$arm.log"
    if [[ "$arm" == patched ]];then grep -q 'the_arena_keep_switch_keeps_the_warm_manifest ... ok' "$out/$arm.log";fi
    grep '^test result:' "$out/$arm.log"
done
