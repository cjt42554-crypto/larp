#!/usr/bin/env bash
# Keep the short windows and full rotations in separate paired tables.
set -euo pipefail
kit="$(cd "$(dirname "$0")" && pwd)"
projects="$(realpath -e "${1:?project directory}")"
bin="$(realpath -e "${2:?binary directory}")"
out="$(realpath -m "${3:?new output directory}")"
cpu="${4:?logical CPU}"
mkdir "$out"
suffix=
launcher=()
if [[ -n "${DENSITY_WINE:-}" ]];then
    suffix=.exe
    launcher=(--launcher "$DENSITY_WINE")
fi
for group in windows rotation; do
    grid=(--case 896:1:75 --case 1023:1:75 --case 1024:1:75 --case 1025:1:75 --case 1152:1:75 --case 1024:4:75)
    if [[ $group == rotation ]];then grid=(--case 1024:1:1024 --case 1024:4:1024);fi
    for pair in grouping traversal;do
        left=paired-split
        right=single-split
        if [[ $pair == traversal ]];then left=single-split;right=single-wrapped;fi
        python3 -B "$kit/compare.py" "$projects/frozen-run.py" "$out/$group-$pair" \
            --cpu "$cpu" --rounds 10 "${launcher[@]}" "${grid[@]}" \
            --control-source "$projects/$left/source.json" --control-bin "$bin/$left-bin$suffix" --control-tests "$bin/$left-tests$suffix" \
            --candidate-source "$projects/$right/source.json" --candidate-bin "$bin/$right-bin$suffix" --candidate-tests "$bin/$right-tests$suffix"
        echo "verified $group $pair"
    done
done
