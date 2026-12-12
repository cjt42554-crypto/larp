#!/usr/bin/env bash
# Recheck the all-even busy case, using the exact same Wine executables as run-probes.sh.
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)"
out="$(realpath -e "${1:?existing measurement directory with bin}")"
extra="$(realpath -m "${2:?new output directory}")"
: "${WINE:?Wine executable}"
: "${WINEPREFIX:?same isolated Wine prefix as the preceding Wine measurements}"
export LARP_AUDIO_LOCK=0 LARP_XMA_PRIORITY=1 WINEPREFIX WINEDEBUG=-all WINEDLLOVERRIDES='mscoree=d;mshtml=d'
export VK_DRIVER_FILES="$out/no-gpu.json"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES LARP_XMA_DUMP LARP_VOICE_LOG
mkdir "$extra"
cd "$out"
runner=(taskset -c "${PROBE_CPUS:-4-7}" xvfb-run -a python3 -B)
common=(--scenarios even --rounds 8 --ticks 300 --voices 96 --target x86_64-pc-windows-gnu --wine "$(realpath -e "$WINE")")
for batch in first second;do
    order=(refill plain)
    if [[ $batch == second ]];then order=(plain refill);fi
    for kind in "${order[@]}";do
        if [[ $kind == refill ]];then
            "${runner[@]}" "$src/refill/refill_matrix.py" "$src/kit" bin "$extra/$batch-$kind" --raw --spec 4/4 "${common[@]}"
        else
            "${runner[@]}" "$src/kit/matrix.py" bin "$extra/$batch-$kind" --kind plain --ring 4 --batch 4 "${common[@]}"
        fi
    done
done
