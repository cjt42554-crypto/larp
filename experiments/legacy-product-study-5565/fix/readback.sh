#!/usr/bin/env bash
# Record actual output words and validate the exact device programs.
set -euo pipefail
out=$(realpath -e "$1")
run=$(realpath -m "$2")
shift 2
mkdir "$run"
export WINEPREFIX="$LEGACY_PREFIX" WINEDLLOVERRIDES="d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d"
export WINEDEBUG=-all DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
export XDG_CACHE_HOME="$run/cache" TMPDIR="$run/tmp"
mkdir "$TMPDIR" "$XDG_CACHE_HOME"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG RADV_DEBUG
unset VKD3D_SHADER_DUMP_PATH VKD3D_SHADER_OVERRIDE RADV_PERFTEST VKD3D_SHADER_CACHE_PATH
unset LARP_HOST_FLOAT LARP_HOST_NVIDIA LARP_HOST_MAX_WAVE
cd "$run"
for arm in "$@"; do
  exe="$out/$arm-larp-shader.exe"
  test -f "$exe"
  for card in radeon nvidia; do
    if [[ $card == radeon ]];then
        export VK_DRIVER_FILES="$RADEON_DRIVER"
        adapter=1002:13c0
    else
        export VK_DRIVER_FILES="$NVIDIA_DRIVER"
        adapter=10de:2d59
    fi
    test -s "$VK_DRIVER_FILES"
    dir="$run/$card-$arm"
    mkdir "$dir"
    export SIGN_OUTPUT="Z:$dir"
    rc=0
    timeout --kill-after=5 360 xvfb-run -a "$LEGACY_WINE" "$exe" --test-threads=1 --nocapture --ignored --exact \
      emit::buffer_tests::gpu::compare::accumulated_products >"$dir/test.log" 2>&1 || rc=$?
    if [[ "$rc" != 0 && "$rc" != 101 ]];then tail -12 "$dir/test.log";exit 1;fi
    grep -q "ADAPTER $adapter " "$dir/test.log" || { tail -10 "$dir/test.log";exit 1; }
    grep '^ACCUMULATED 172032 ' "$dir/test.log" || { tail -14 "$dir/test.log";exit 1; }
    if [[ "$rc" == 101 ]];then grep -q 'nonmatching accumulated results' "$dir/test.log";fi
    for f in "$dir"/*.dxil; do
        "$CHECK_DXV" "$f" >"$f.validation" 2>&1
        grep -q 'Validation succeeded.' "$f.validation"
        "$CHECK_DXC" -dumpbin "$f" >"$f.ll"
    done
    echo "$card $arm exit=$rc"
  done
done
