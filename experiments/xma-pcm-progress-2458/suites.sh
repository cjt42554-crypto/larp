#!/usr/bin/env bash
# Compare native audio and formats libraries with Windows GNU builds on disposable storage.
set -euo pipefail
dest=$(realpath -e "$1")
platform=$2
shift 2
test "$#" -gt 0
export CARGO_TARGET_DIR="$dest/target-$platform" CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0
export RUST_BACKTRACE=0 TMPDIR="$dest/tmp-$platform" XDG_CACHE_HOME="$dest/cache-$platform"
mkdir -p "$TMPDIR" "$XDG_CACHE_HOME"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
if [[ "$platform" == windows ]];then
    export WINEPREFIX="$XMA_WINEPREFIX" WINEDEBUG=-all WINEDLLOVERRIDES='mscoree=d;mshtml=d' VK_DRIVER_FILES="$dest/no-device.json"
    path=$(printf '%s' "$TMPDIR" | tr / '\\')
    export TEMP="Z:$path" TMP="Z:$path"
    units=(larp-formats larp-hle)
elif [[ "$platform" == native ]];then
    units=(larp-formats larp-audio-tests diagnostics)
else
    exit 2
fi
for arm in "$@";do
    cd "$dest/$arm"
    # Exports share a target directory. Force rebuilds of all local source crates.
    find crates tools/audio-tests -type f \( -name '*.rs' -o -name 'Cargo.toml' \) -exec touch {} +
    for unit in "${units[@]}";do
        name="$unit"
        opts=()
        command=()
        file=$dest/$platform-$arm-$unit
        if [[ "$platform" == windows ]];then
            opts+=(--target x86_64-pc-windows-gnu)
            command=(xvfb-run -a "${XMA_WINE:-wine}")
        elif [[ "$unit" != larp-formats ]];then
            opts+=(--manifest-path tools/audio-tests/Cargo.toml)
            name=larp-audio-tests
            if [[ "$unit" == diagnostics ]];then opts+=(--features diagnostics);fi
        fi
        cargo test --locked --offline --lib -j 3 -p "$name" --no-run --message-format=json "${opts[@]}" >"$file.jsonl" 2>"$file.build" || {
            tail -7 "$file.build"
            jq -r 'select(.reason=="compiler-message" and .message.level=="error")|.message.rendered' "$file.jsonl" | head -25
            exit 1
        }
        exe=$(jq -er --arg name "${name//-/_}" 'select(.reason=="compiler-artifact" and .target.name==$name and .profile.test and .fresh==false)|.executable' "$file.jsonl")
        cp "$exe" "$file.bin"
        if [[ "$platform" == windows ]];then mv "$file.bin" "$file.exe";file_name="$file.exe";else file_name="$file.bin";fi
        hash=$(sha256sum "$file_name"|cut -d' ' -f1)
        timeout --kill-after=8 420 "${command[@]}" "$file_name" --test-threads=1 --nocapture >"$file.log" 2>&1 || {
            tail -14 "$file.log"
            exit 1
        }
        grep -Eq '^test result: ok\. [1-9][0-9]* passed; 0 failed;' "$file.log"
        awk -v host="$platform" -v arm="$arm" -v unit="$unit" -v hash="$hash" 'BEGIN{OFS="\t"} /^test result:/ {print host,arm,unit,$4,$6,$8,$12,hash}' "$file.log" |tee -a "$dest/$platform.tsv"
    done
done
