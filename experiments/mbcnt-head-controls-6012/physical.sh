#!/usr/bin/env bash
# One physical adapter and a clean libtest process per case.
set -euo pipefail
out=$(realpath -e "$1")
logs=$(realpath -m "$2")
phase=$3
mkdir -p "$logs/cache" "$logs/tmp"
export TMPDIR="$logs/tmp" XDG_CACHE_HOME="$logs/cache"
export WINEPREFIX="$WAVE_PREFIX" WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG RADV_DEBUG
unset VKD3D_SHADER_DUMP_PATH VKD3D_SHADER_OVERRIDE RADV_PERFTEST VKD3D_SHADER_CACHE_PATH
unset LARP_HOST_FLOAT LARP_HOST_NVIDIA LARP_HOST_MAX_WAVE LARP_ADAPTER LARP_SHADER_OPT
topic=emit::buffer_tests::gpu::a7_mbcnt_all_ones_fast_path_eliminates_countbits
width=emit::buffer_tests::gpu::mbcnt_readback_distinguishes_host_and_guest_wave_widths
cd "$logs"
one() {
    local card=$1 arm=$2 tag=$3
    local base="$card-$tag" rc=0 marker
    local args=()
    if [[ $card == radeon ]];then
        export VK_DRIVER_FILES="$RADEON_DRIVER"
        marker='Found device: AMD .*RADV'
    else
        export VK_DRIVER_FILES="$NVIDIA_DRIVER"
        marker='Found device: NVIDIA .*5060'
    fi
    test -s "$VK_DRIVER_FILES" && test -s "$out/$arm-larp-shader.exe"
    test ! -e "$base.log"
    if [[ "$phase" == focus || "$phase" == controls ]];then args=(--exact "$topic");fi
    if [[ "$phase" == controls ]];then export CTRL_DUMP="Z:$logs/$base.dxil";fi
    if [[ "$phase" == widths ]];then args=(--ignored --exact "$width");fi
    timeout --kill-after=12 1500 xvfb-run -a "$WAVE_WINE" "$out/$arm-larp-shader.exe" \
        --test-threads=1 --nocapture "${args[@]}" >"$base.log" 2>&1 || rc=$?
    if [[ "$rc" != 0 && "$rc" != 101 ]];then tail -12 "$base.log";exit 1;fi
    grep -Eiq "$marker" "$base.log"
    grep -Eq '^test result: (ok|FAILED)\.' "$base.log"
    if [[ $phase == focus && $arm != main ]];then test "$rc" = 0;fi
    if [[ $phase == widths && $arm == moved ]];then test "$rc" = 101;fi
    if [[ $phase == widths && $arm != moved ]];then test "$rc" = 0;fi
    if [[ "$phase" == controls ]];then
        grep '^CONTROL recorded=' "$base.log"
        if [[ $rc == 101 ]];then grep -q 'single-thread v_mbcnt_lo must retain the lane-index operation' "$base.log";fi
        "$DXV" "$base.dxil" >"$base.dxv.log" 2>&1
        grep -Fq 'Validation succeeded.' "$base.dxv.log"
        "$DXC" -dumpbin "$base.dxil" >"$base.ll"
    fi
    echo "$phase $base $rc"
}
for card in radeon nvidia;do
    case "$phase" in
        focus)
            for r in {1..8};do
                arms=(main head)
                if ((r%2==0));then arms=(head main);fi
                for arm in "${arms[@]}";do one "$card" "$arm" "$arm-$r";done
            done
            for r in 1 2 3;do one "$card" trace "trace-$r";done
            ;;
        widths)
            one "$card" width width
            for r in 1 2 3;do
                suffix="-$r"
                if [[ $r == 1 ]];then suffix='';fi
                arms=(rows moved)
                if [[ $r == 2 ]];then arms=(moved rows);fi
                for arm in "${arms[@]}";do one "$card" "$arm" "extra-width-$arm$suffix";done
            done
            ;;
        controls)
            for arm in live literal values overwritten;do one "$card" "$arm" "$arm";done
            ;;
        full) one "$card" head full;;
        parent) one "$card" main parent;;
        *) exit 2;;
    esac
done
