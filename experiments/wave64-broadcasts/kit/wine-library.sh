#!/usr/bin/env bash
# Serial library tests on one pinned driver, with an isolated output directory.
set -euo pipefail
exe=$(realpath -e "$1")
out=$(realpath -m "$2")
card=$3
shift 3
case "$card" in
    nvidia) marker='Found device: NVIDIA .*5060';;
    radeon) marker='Found device: AMD .*RADV';;
    *) exit 2;;
esac
test -s "$PROBE_ICD" && test -d "$PROBE_PREFIX"
mkdir "$out"
cd "$out"
mkdir tmp cache
export WINEPREFIX="$PROBE_PREFIX" VK_DRIVER_FILES="$PROBE_ICD" WINEDEBUG=-all
export TMPDIR="$out/tmp" XDG_CACHE_HOME="$out/cache"
export WINEDLLOVERRIDES="d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d" VKD3D_DEBUG=info
export VKD3D_SHADER_CACHE=0 __GL_SHADER_DISK_CACHE=0 MESA_SHADER_CACHE_DISABLE=true DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG VKD3D_SHADER_DUMP_PATH
unset VKD3D_SHADER_OVERRIDE VKD3D_SHADER_CACHE_PATH RADV_DEBUG RADV_PERFTEST LARP_HOST_FLOAT LARP_HOST_NVIDIA
unset LARP_HOST_MAX_WAVE LARP_SHADER_OPT LARP_DEFER_DISCARDS
status=0
timeout --kill-after=10 1200 xvfb-run -a "$WINE" "$exe" --test-threads=1 --nocapture "$@" >suite.log 2>&1 || status=$?
test "$status" = 0 || test "$status" = 101 || { tail -n10 suite.log|cut -c1-150;exit 1; }
grep -Eq '^test result: (ok|FAILED)\. [0-9]+ passed;' suite.log
grep -Eiq "$marker" suite.log
printf '%s %s exit %d ' "$(basename "$exe")" "$card" "$status"
grep '^test result:' suite.log
printf '%s\n' "$status" >status.txt
