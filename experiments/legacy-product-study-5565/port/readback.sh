#!/usr/bin/env bash
# Use one physical adapter per process. An expected numerical failure still needs complete output.
set -euo pipefail
out=$(realpath -e "$1")
dest=$(realpath -m "$2")
shift 2
mkdir "$dest"
export WINEPREFIX="$LEGACY_PREFIX" WINEDLLOVERRIDES="d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d"
export WINEDEBUG=-all DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
export XDG_CACHE_HOME="$dest/cache" TMPDIR="$dest/tmp"
mkdir "$TMPDIR" "$XDG_CACHE_HOME"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG RADV_DEBUG
unset VKD3D_SHADER_DUMP_PATH VKD3D_SHADER_OVERRIDE RADV_PERFTEST VKD3D_SHADER_CACHE_PATH
unset LARP_HOST_FLOAT LARP_HOST_NVIDIA LARP_HOST_MAX_WAVE
cd "$dest"
for arm in "$@";do
    exe="$out/probe-$arm-larp-shader.exe"
    test -f "$exe"
    for card in radeon nvidia;do
        if [[ "$card" == radeon ]];then
            icd=$RADEON_DRIVER
            vendor=1002
        else
            icd=$NVIDIA_DRIVER
            vendor=10de
        fi
        export VK_DRIVER_FILES="$icd"
        test -s "$icd"
        for kind in strict pairs;do
            if [[ "$kind" == strict ]];then
                testname=host_float_tests::strict_legacy_mul::physical_and_forced_profiles
            else
                testname=compare::integer_products
            fi
            log="$card-$arm-$kind.log"
            result=0
            timeout --kill-after=7 180 xvfb-run -a "$LEGACY_WINE" "$exe" --test-threads=1 --nocapture \
                --ignored --exact "emit::buffer_tests::gpu::$testname" >"$log" 2>&1 || result=$?
            [[ "$result" == 0 || "$result" == 101 ]] || { tail -12 "$log";exit 1; }
            grep -Eq 'test result: (ok\. 1 passed; 0 failed|FAILED\. 0 passed; 1 failed)' "$log"
            if [[ "$kind" == strict ]];then
                grep -Eq "DEVICE revision=$arm vendor=$vendor .*wine=true" "$log"
                grep -E "SUMMARY revision=$arm mode=physical-actual .* checked=47 " "$log"
                if [[ "$result" == 101 ]];then grep -q 'strict DX9 legacy multiplication mismatches' "$log";fi
            else
                grep -Eq "ADAPTER $vendor:" "$log"
                grep -E 'RESULT 9408 [0-9]+' "$log"
            fi
            printf '%s\t%s\t%s\t%s\n' "$arm" "$card" "$kind" "$result" | tee -a exits.tsv
        done
    done
done
