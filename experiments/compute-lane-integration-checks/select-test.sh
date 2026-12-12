#!/usr/bin/env bash
# Run the synthetic library or one selected group on a physical device.
set -euo pipefail
out=$(realpath -e "$1")
label=$2
shift 2
test -d "$SELECT_PREFIX" && test -s "$SELECT_ICD"
export WINEPREFIX="$SELECT_PREFIX" WINEDLLOVERRIDES="d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d"
export WINEDEBUG=-all DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
export VK_DRIVER_FILES="$SELECT_ICD"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG RADV_DEBUG
unset VKD3D_SHADER_DUMP_PATH VKD3D_SHADER_OVERRIDE RADV_PERFTEST VKD3D_SHADER_CACHE_PATH
unset LARP_HOST_FLOAT LARP_HOST_NVIDIA LARP_HOST_MAX_WAVE
[[ "$label" =~ ^[a-z0-9-]+$ ]]
dest=$out/$label
mkdir "$dest"
cd "$dest"
export XDG_CACHE_HOME="$dest/cache" TMPDIR="$dest/tmp"
mkdir "$TMPDIR" "$XDG_CACHE_HOME"
filter=()
if [[ "$label" == *-read ]];then
    filter=(--exact --ignored emit::partial_wave_tests::a_select_in_the_second_half_of_a_wave64_reads_the_high_mask_word)
fi
for arm in "$@";do
    exe="$out/$arm-larp-shader.exe"
    test -s "$exe"
    log="$arm.log"
    rc=0
    timeout --kill-after=15 1800 xvfb-run -a "$SELECT_WINE" "$exe" --test-threads=1 --nocapture "${filter[@]}" >"$log" 2>&1||rc=$?
    echo "$arm $rc"
    if [[ $rc != 0 && $rc != 101 ]];then tail -12 "$log";exit 1;fi
    if [[ "$label" == *-read ]];then
        if [[ $rc == 101 ]];then
            test "$arm" == retest-opt
            grep -q 'test result: FAILED. 0 passed; 1 failed; 0 ignored;' "$log"
            grep -q 'lane 32, mask 0x0000000680000001' "$log"
        else
            grep -q 'test result: ok. 1 passed; 0 failed; 0 ignored;' "$log"
            grep -q 'both halves matched both select masks and first-lane broadcasts' "$log"
        fi
    else
        grep -Eq '^test result: (ok|FAILED)\. [1-9][0-9]* passed;' "$log"
    fi
    grep -Eiq "$SELECT_DEVICE" "$log"
    grep -E '^test result:|^    emit::' "$log" |tail -10|cut -c1-158
done
