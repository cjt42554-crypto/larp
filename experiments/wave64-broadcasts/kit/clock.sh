#!/usr/bin/env bash
# Run the generated test support against a single adapter per process.
set -euo pipefail
base=$(realpath -e "$1")
exe=$(realpath -e "$2")
phase=$3
card=$4
name=$5
test "$card" = nvidia || test "$card" = radeon
[[ $name =~ ^[0-9a-z-]+$ ]]
export WINEPREFIX="$PROBE_PREFIX" WINEDEBUG=-all RUST_MIN_STACK=33554432
export LANE_CARD="$card" LANE_GUEST="Z:$base/guest"
export VKD3D_DEBUG=info VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG RADV_DEBUG VKD3D_SHADER_DUMP_PATH
unset VKD3D_SHADER_OVERRIDE RADV_PERFTEST VKD3D_SHADER_CACHE_PATH LARP_HOST_MAX_WAVE LARP_HOST_FLOAT LARP_HOST_NVIDIA LARP_SHADER_OPT
unset LANE_TIMING LANE_REVERSE
case "$phase" in
    emit)
        dest="$base/container/$name/$card"
        export WINEDLLOVERRIDES="mscoree=d;mshtml=d" VK_DRIVER_FILES="$base/unavailable.json"
        runner=emit_chains
        ;;
    verify|time|reverse)
        a=$6; b=$7
        [[ "$a$b" =~ ^[0-9a-z-]+$ ]]
        dest="$base/runs/$name-$card-$a-$b"
        export WINEDLLOVERRIDES="d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d" VK_DRIVER_FILES="$PROBE_ICD"
        export DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
        export LANE_A="Z:$base/container/$a/$card" LANE_B="Z:$base/container/$b/$card"
        if [[ "$phase" != verify ]];then export LANE_TIMING=1;fi
        if [[ "$phase" == reverse ]];then export LANE_REVERSE=1;fi
        runner=compare_chains
        ;;
    *) exit 2;;
esac
test ! -e "$dest"; mkdir -p "$dest"
cd "$dest"
mkdir tmp cache
export LANE_OUTPUT="Z:$dest" TMPDIR="$dest/tmp" XDG_CACHE_HOME="$dest/cache"
timeout --kill-after=10 1200 xvfb-run -a "$WINE" "$exe" --test-threads=1 --nocapture --ignored --exact \
    "emit::buffer_tests::gpu::clock::$runner" >run.log 2>&1 || { tail -18 run.log |cut -c1-190;exit 1; }
grep -q 'test result: ok. 1 passed; 0 failed;' run.log
if [[ $phase == emit ]];then
    test "$(find . -name '*.dxil'|wc -l)" = 24
    for f in *.dxil;do
        "$DXV" "$f" >"$f.validation" 2>&1
        grep -q 'Validation succeeded.' "$f.validation"
        "$DXC" -dumpbin "$f" >"$f.ll"
    done
else
    grep -E '^adapter=|^readback ' run.log >reads.txt
    if [[ $card == nvidia ]];then grep -q 'adapter=10de:2d59' reads.txt;else grep -q 'adapter=1002:13c0' reads.txt;fi
    n=96
    if [[ $phase == verify ]];then n=48;fi
    test "$(grep -c '^readback ' reads.txt)" = "$n" || { head -3 reads.txt;exit 1; }
    if [[ $phase != verify ]];then test "$(wc -l <pairs.tsv)" = 3073;fi
fi
echo "checked $phase $name $card"
