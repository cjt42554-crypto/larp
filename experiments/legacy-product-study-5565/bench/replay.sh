#!/usr/bin/env bash
set -euo pipefail
out=$(realpath -e "$1")
card=$2
a=$3
b=$4
run=$5
test -d "$LEGACY_PREFIX" && test -s "$LEGACY_ICD"
export WINEPREFIX="$LEGACY_PREFIX" WINEDLLOVERRIDES="d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d"
export WINEDEBUG=-all DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
export VK_DRIVER_FILES="$LEGACY_ICD" RUST_MIN_STACK=33554432
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG RADV_DEBUG
unset VKD3D_SHADER_DUMP_PATH VKD3D_SHADER_OVERRIDE RADV_PERFTEST VKD3D_SHADER_CACHE_PATH
unset LARP_HOST_FLOAT LARP_HOST_NVIDIA LARP_HOST_MAX_WAVE
[[ "$run" =~ ^[0-9a-z_-]+$ ]]
dest="$out/$run-$card-$a-$b"
mkdir "$dest"
cd "$dest"
export XDG_CACHE_HOME="$dest/cache" TMPDIR="$dest/tmp"
mkdir "$TMPDIR" "$XDG_CACHE_HOME"
export LEGACY_CARD="$card" LEGACY_OUTPUT="Z:$dest" LEGACY_GUEST="Z:$out/guest"
export LEGACY_A="Z:$out/container/$a/$card" LEGACY_B="Z:$out/container/$b/$card"
exe="$out/base-larp-shader.exe"
test -s "$exe"
timeout --kill-after=12 1200 xvfb-run -a "$LEGACY_WINE" "$exe" --test-threads=1 --nocapture --ignored --exact \
    emit::buffer_tests::gpu::chain::compare_chains >device.log 2>&1||{ tail -15 device.log |cut -c1-220;exit 1; }
grep -Eq 'test result: ok\. 1 passed; 0 failed;' device.log
grep -E '^adapter=|^readback ' device.log >reads.txt
tail -2 reads.txt
if [[ -n "${LEGACY_TIMING:-}" ]];then wc -l pairs.tsv;fi
