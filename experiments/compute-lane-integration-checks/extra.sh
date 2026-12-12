#!/usr/bin/env bash
# Explicitly run the two ignored non-benchmark tests with their actual prerequisites.
set -euo pipefail
out=$(realpath -e "$1")
profile=$2
export WINEPREFIX="$LEGACY_PREFIX" WINEDEBUG=-all
export VK_DRIVER_FILES="$LEGACY_ICD" WINEDLLOVERRIDES="d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d"
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
test -f "$WINDOWS_DXC/dxc.exe"
test -f "$WINDOWS_DXC/dxil.dll"
win=$(printf '%s' "$WINDOWS_DXC" |tr / '\\')
export WINEPATH="Z:$win" LARP_DXIL="Z:$win\\dxil.dll"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG RADV_DEBUG
dest="$out/extra-$profile"
mkdir "$dest"
cd "$dest"
export TMPDIR="$dest" XDG_CACHE_HOME="$dest/cache"
if [[ "$profile" == tools ]];then
    export WINEDLLOVERRIDES="mscoree=d;mshtml=d"
    name=emit::lower::cube_least_level_tests::cube_sample_level_uses_the_maximum_of_log_lod_and_the_selected_clamp
else
    name=emit::tail_tests::partial_wave_covers_a_6_by_6_group_without_writing_past_it
    export VKD3D_DEBUG=info
fi
for arm in upstream combined broadcast;do
    timeout --kill-after=5 190 xvfb-run -a "$LEGACY_WINE" "$out/$arm-larp-shader.exe" --test-threads=1 \
        --nocapture --ignored --exact "$name" >"$arm.log" 2>&1 || { tail -17 "$arm.log" |cut -c1-194;exit 1; }
    grep -Fq 'test result: ok. 1 passed; 0 failed;' "$arm.log"
    if [[ "$profile" != tools ]];then
        grep -Eq "$LEGACY_DEVICE" "$arm.log"
        grep -F 'all 36 values and 28 padding words matched' "$arm.log"
    fi
    grep '^test result:' "$arm.log"
done
