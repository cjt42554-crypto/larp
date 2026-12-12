#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

tools=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
work=$(realpath -e "${1:?set the prepared and built work directory}")
mode=${2:?set emit, time, or address}
case "$mode" in emit|time|address) ;; *) exit 2 ;; esac
export MIP_WINEPREFIX=$(realpath -e "${MIP_WINEPREFIX:?set an already provisioned Wine prefix}")
export MIP_WINDOWS_DXIL=$(realpath -e "${MIP_WINDOWS_DXIL:?set the Windows dxil.dll path}")
MIP_WINE=$(realpath -e "$(command -v "${MIP_WINE:-wine}")")
MIP_DXV=$(realpath -e "$(command -v "${MIP_DXV:-dxv}")")
MIP_DXC=$(realpath -e "$(command -v "${MIP_DXC:-dxc}")")
export MIP_WINE MIP_DXV MIP_DXC
radeon=$(realpath -e "${POINT_RADV_ICD:?set the RADV Vulkan ICD JSON}")
nvidia=$(realpath -e "${POINT_NVIDIA_ICD:?set the NVIDIA Vulkan ICD JSON}")
runner=(bash)
if [[ -n "${POINT_CPU_LIST:-}" ]]; then runner=(taskset -c "$POINT_CPU_LIST" bash); fi

init_case() {
    local dir=$1
    mkdir "$dir"
    mkdir "$dir/cache" "$dir/tmp" "$dir/guest"
    cp "$tools/case.sh" "$dir/run.sh"
    cp "$work/guest/"*.gcn "$dir/guest/"
}

setup_arm_paths() {
    local case_root=$1 a=$2 b=$3
    printf '%s\n' "$work/bin/$a.exe" >"$case_root/exe-signed.path"
    printf '%s\n' "$work/bin/$b.exe" >"$case_root/exe-hybrid.path"
}

invoke() {
    local case_root=$1 phase=$2 adapter=$3
    local icd=$radeon
    if [[ $adapter == nvidia ]]; then icd=$nvidia; fi
    if ! (cd "$case_root" && MIP_VULKAN_ICD="$icd" TMPDIR="$case_root/tmp" XDG_CACHE_HOME="$case_root/cache" \
        "${runner[@]}" "$case_root/run.sh" "$phase" "$adapter") >"$case_root/$adapter-$phase.log" 2>&1; then
        tail -30 "$case_root/$adapter-$phase.log"
        return 1
    fi
}

if [[ $mode == address ]]; then
    mkdir -p "$work/matches"
    for role in imul insert recip plainbits narrow; do
        dest="$work/matches/signed-$role"
        init_case "$dest"
        setup_arm_paths "$dest" signed "$role"
        for card in radeon nvidia; do
            invoke "$dest" signed-check "$card"
            for shader in "$dest/capture/$card/address-hybrid/"*.dxil; do
                "$MIP_DXV" "$shader" >"$shader.dxv.log" 2>&1
            done
        done
    done
    exit
fi

mkdir -p "$work/wide"
while IFS= read -r pair; do
    a=${pair%-*}
    b=${pair#*-}
    dest="$work/wide/$pair"
    if [[ $mode == emit ]]; then
        init_case "$dest"
        setup_arm_paths "$dest" "$a" "$b"
        sha256sum "$work/bin/$a.exe" "$work/bin/$b.exe" "$work/bin/wide.exe" >"$dest/exe-hashes"
        for card in radeon nvidia; do
            invoke "$dest" emit "$card"
            (cd "$dest/capture/$card" && sha256sum */tap*.dxil */tap*.bindings >hashes)
        done
    else
        test ! -e "$dest/summary.tsv"
        sha256sum --check --quiet "$dest/exe-hashes"
        cmp "$tools/case.sh" "$dest/run.sh"
        printf '%s\n' "$work/bin/wide.exe" >"$dest/exe-signed.path"
        for card in radeon nvidia; do
            for phase in check time; do
                (cd "$dest/capture/$card" && sha256sum --check --quiet hashes)
                invoke "$dest" "$phase" "$card"
            done
        done
        python3 -B "$tools/capture_summary.py" radeon="$dest/capture/radeon/pairs.tsv" \
            nvidia="$dest/capture/nvidia/pairs.tsv" >"$dest/summary.tsv"
    fi
done <"$tools/../pairs.txt"
