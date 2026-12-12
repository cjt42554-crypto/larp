#!/usr/bin/env bash
set -euo pipefail
bin=$(realpath -e "$1")
out=$(realpath -m "$2")
kind=$3
programs=$4
export SELECT_WIDTHS=$5 SELECT_SIZES=$6
mkdir "$out"
mkdir "$out/tmp" "$out/cache" "$out/captures"
export TMPDIR="$out/tmp" XDG_CACHE_HOME="$out/cache"
export WINEPREFIX="$SELECT_PREFIX" WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG RADV_DEBUG
unset VKD3D_SHADER_DUMP_PATH VKD3D_SHADER_OVERRIDE RADV_PERFTEST VKD3D_SHADER_CACHE_PATH
unset LARP_HOST_FLOAT LARP_HOST_NVIDIA LARP_HOST_MAX_WAVE LARP_ADAPTER LARP_SHADER_OPT SELECT_EMIT_ONLY
export SELECT_DUMP="Z:$out/captures" SELECT_CASES="$programs"
case "$kind" in
emit) export WINEDLLOVERRIDES="mscoree=d;mshtml=d" VK_DRIVER_FILES="$out/absent.json" SELECT_EMIT_ONLY=1 ;;
radeon) export VK_DRIVER_FILES="$RADEON_DRIVER"; marker='Found device: AMD .*RADV';;
nvidia) export VK_DRIVER_FILES="$NVIDIA_DRIVER";marker='Found device: NVIDIA .*5060';;
*) exit 2;;
esac
cd "$out"
code=0
timeout --kill-after=10 540 xvfb-run -a "$SELECT_WINE" "$bin" --test-threads=1 --nocapture --exact --ignored \
   emit::buffer_tests::gpu::firstlane_dimension_probe >test.log 2>&1 || code=$?
if [[ "$kind" != emit ]];then grep -Eiq "$marker" test.log;fi
grep -Eq '^test result: (ok|FAILED)\.' test.log || { tail -16 test.log;exit 1; }
echo "$code" >code
if [[ "$code" != 0 ]];then
    if [[ $code != 101 ]] || ! grep -q '^DIM_READ' test.log;then
        tail -14 test.log|cut -c1-165
        exit "$code"
    fi
fi
if [[ $code == 0 ]];then grep -q '^test result: ok. 1 passed; 0 failed;' test.log;fi
count=0
for f in captures/*.dxil;do
    "$DXV" "$f" >"$f.validation" 2>&1 || { tail -6 "$f.validation";exit 1; }
    grep -Fq 'Validation succeeded.' "$f.validation"
    "$DXC" -dumpbin "$f" >"$f.ll"
    count=$((count+1))
done
echo "$kind $programs $SELECT_WIDTHS $SELECT_SIZES $count validated"
