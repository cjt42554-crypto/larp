#!/usr/bin/env bash
set -euo pipefail
binary=$(realpath -e "$1")
input=$(realpath -e "$2/fixtures.tsv")
out=$(realpath -m "$3")
card=$4
mkdir "$out" && mkdir "$out/cache" "$out/tmp" "$out/dump" || exit 1
export XDG_CACHE_HOME="$out/cache" TMPDIR="$out/tmp"
unset VK_ICD_FILENAMES VK_ADD_DRIVER_FILES DISPLAY WAYLAND_DISPLAY VKD3D_SHADER_DUMP_PATH VKD3D_SHADER_OVERRIDE
unset VKD3D_CONFIG VKD3D_SHADER_CACHE_PATH RADV_DEBUG RADV_PERFTEST LARP_HOST_MAX_WAVE LARP_HOST_NVIDIA LARP_HOST_FLOAT LARP_SHADER_OPT
unset PROBE_GPU PROBE_MAX32 PROBE_COST
cd "$out"
args=(--ignored --exact emit::partial_wave_tests::generated_lane_programs --test-threads=1 --nocapture)
cmd=()
case "$card" in
    nvidia|radeon)
        export WINEPREFIX="$PROBE_PREFIX" VK_DRIVER_FILES="$PROBE_ICD"
        export PROBE_RESULTS="Z:$out/dump" PROBE_FIXTURES="Z:$input" PROBE_GPU=1
        export WINEDLLOVERRIDES="d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d" WINEDEBUG=-all
        export VKD3D_DEBUG=info VKD3D_SHADER_CACHE=0 __GL_SHADER_DISK_CACHE=0 MESA_SHADER_CACHE_DISABLE=true DXVK_CONFIG="dxgi.hideNvidiaGpu = False"
        cmd=(xvfb-run -a "$WINE")
        if [[ $card == nvidia ]];then export PROBE_MAX32=1; adapter='Found device: NVIDIA .*5060';else adapter='Found device: AMD .*RADV';fi
        ;;
    host|cost)
        export PROBE_RESULTS="$out/dump" PROBE_FIXTURES="$input"
        if [[ $card == cost ]];then export PROBE_COST=1;fi
        ;;
    *) exit 2;;
esac
timeout --kill-after=8 720 "${cmd[@]}" "$binary" "${args[@]}" >test.log 2>&1 || { tail -16 test.log|cut -c1-250;exit 1; }
grep -q 'test result: ok. 1 passed; 0 failed;' test.log
if [[ -n ${adapter:-} ]];then grep -Eiq "$adapter" test.log;fi
n=$(awk -F '\t' -v card="$card" 'NR>1 && (card!="nvidia" || $3==32){n++} END{print n}' "$input")
grep -E "LANE_COUNT $n$" test.log|tail -1
test "$(wc -l <dump/records.tsv)" = "$((n+1))"
echo "Verified $card $n"
