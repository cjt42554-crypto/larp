#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "${1:?local Git repository}" && pwd)"
mkdir -p "$2"
out="$(cd "$2" && pwd)"
fixture="$(realpath -e "${3:?synthetic stereo fixture}")"
kit="$(cd "${4:-$bundle}" && pwd)"
pin=145c11692b41ed418526c09f40c88cd2551d57ca
work="$out/head"
mkdir -p "$out/receipts" "$out/binaries"
if [[ ! -f "$work/Cargo.toml" ]];then
    mkdir "$work"
    git -C "$repo" archive "$pin"|tar -xf - -C "$work"
fi
python3 -B "$kit/split-source.py" "$repo" "$out/arms"
export CARGO_TARGET_DIR="$out/target" CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0
export WINEPREFIX
WINEPREFIX="$(realpath -e "${XMA_WINEPREFIX:?standalone Wine prefix}")"
export WINEDEBUG=-all WINEDLLOVERRIDES="mscoree=d;mshtml=d" VK_DRIVER_FILES="$out/no-gpu.json"
export TMPDIR="$out/tmp" XDG_CACHE_HOME="$out/cache"
mkdir -p "$TMPDIR" "$XDG_CACHE_HOME"
unset WAYLAND_DISPLAY DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG
wine="${XMA_WINE:-wine}"
for arm in ${XMA_ARMS:-145c1169 06e452d9 f21a0d60 4649-preserve-pcm buffered combined signed-4649 signed-2818};do
    build="$out/receipts/$arm"
    mkdir -p "$build"
    git -C "$repo" show "$pin:crates/larp-hle/src/modules/audio.rs" > "$work/crates/larp-hle/src/modules/audio.rs"
    if [[ $arm == signed-4649 || $arm == signed-2818 ]];then
        if [[ $arm == signed-4649 ]];then key=f21a0d60; else key=06e452d9; fi
        cp "$out/arms/$key.rs" "$work/crates/larp-formats/src/xma.rs"
        if [[ $arm == signed-4649 ]];then
            git -C "$work" apply --whitespace=error-all "$bundle/pcm-exact.patch"
        fi
        git -C "$work" apply --whitespace=error-all "$bundle/$arm.patch"
        cp "$work/crates/larp-formats/src/xma.rs" "$out/arms/$arm.rs"
    elif [[ $arm == combined ]];then
        git -C "$repo" show "$pin:crates/larp-formats/src/xma.rs" > "$work/crates/larp-formats/src/xma.rs"
        git -C "$work" apply --whitespace=error-all "$bundle/combined-on-main.patch"
        cp "$work/crates/larp-formats/src/xma.rs" "$out/arms/combined.rs"
    fi
    python3 -B "$kit/prepare-worker.py" "$work" "$out/arms/$arm.rs" "$fixture"
    if ! (cd "$work";cargo --config 'profile.test.package.larp-formats.opt-level=2' test --locked --target x86_64-pc-windows-gnu \
        --lib -p larp-hle --no-run --message-format=json -j "${XMA_JOBS:-3}") > "$build/cargo.jsonl" 2>"$build/cargo.log";then
        tail -6 "$build/cargo.log"
        jq -r 'select(.reason=="compiler-message" and .message.level=="error")|.message.rendered' "$build/cargo.jsonl"|head -35
        exit 1
    fi
    exe="$(jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_hle" and .profile.test and .fresh==false)|.executable' "$build/cargo.jsonl")"
    test -f "$exe"
    (cd "$(dirname "$exe")";sha256sum "$(basename "$exe")") > "$build/executable.sha256"
    dest="$out/$arm"
    mkdir "$dest"
    for mode in 0 1 2 3;do
        p="$dest/$mode.tsv"
        export XMA_PROBE_MODE=$mode XMA_PROBE_EXPECTED_MODE=record XMA_PROBE_VALUES="Z:${p//\//\\}"
        timeout --kill-after=5 45 xvfb-run -a "$wine" "$exe" --ignored --exact \
            modules::audio::worker_rounding::decode_thread_inherits_first_submitter_mode \
            --test-threads=1 --nocapture >"$dest/$mode.log" 2>&1 || { tail -14 "$dest/$mode.log";exit 1; }
        rg -q 'test result: ok. 1 passed;' "$dest/$mode.log" || { tail -9 "$dest/$mode.log";exit 1; }
        [[ $(wc -l <"$p") == 4097 ]]
        echo "$arm $mode $(rg -o 'first_rc=.+' "$dest/$mode.log")"
    done
done
