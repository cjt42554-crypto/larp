#!/usr/bin/env bash
set -euo pipefail

bins="$(realpath -e "${1:?folder containing Windows test executables}")"
out="${2:?output folder}"
mkdir -p -- "$out"
out="$(realpath -e "$out")"
export WINEPREFIX
WINEPREFIX="$(realpath -e "${XMA_WINEPREFIX:?isolated preconfigured prefix}")"
export WINEDEBUG=-all LARP_AUDIO_LOCK=0
wine="${XMA_WINE:-wine}"
test ! -e "$out/exe.sha256"
for exe in "$bins/"*.exe; do
    base="$(basename "$exe" .exe)"
    mkdir -- "$out/$base"
    (cd "$bins"; sha256sum "$base.exe") >> "$out/exe.sha256"
    for mode in 0 1 2 3; do
        values="$out/$base/$mode.tsv"
        export XMA_PROBE_MODE="$mode" XMA_PROBE_EXPECTED_MODE=record
        export XMA_PROBE_VALUES="Z:${values//\//\\}"
        timeout --kill-after=5 45 "$wine" "$exe" --ignored \
            --exact audio::worker_rounding::decode_thread_inherits_first_submitter_mode \
            --nocapture --test-threads=1 > "$out/$base/$mode.log" 2>&1
        rg '^test result: ok\. 1 passed;' "$out/$base/$mode.log"
        rg 'first_rc=[0-3] second_rc=[0-3] worker_rc=[0-3] frames=4 compared_pcm_lanes=4096' "$out/$base/$mode.log"
    done
done
