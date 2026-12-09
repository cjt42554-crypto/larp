#!/usr/bin/env bash
set -euo pipefail

proton_files="$(realpath "${1:?usage: run-control.sh PROTON_FILES SCRATCH CHECKOUT_INPUTS TEST_EXE VERSION ADAPTER ICD}")"
scratch="$(realpath "${2:?scratch directory from prepare-prefixes.sh}")"
inputs="$(realpath "${3:?directory with inputs.tsv and three signed DXIL files}")"
exe="$(realpath "${4:?input Rust test executable}")"
version="${5:?stock or ge}"
adapter="${6:?radeon or nvidia}"
icd="$(realpath "${7:?absolute ICD JSON path}")"
case "$version" in stock|ge) ;; *) exit 2 ;; esac
case "$adapter" in
    radeon) pci=1002 ;;
    nvidia) pci=10de ;;
    *) exit 2 ;;
esac

prefix="$scratch/prefix-$version"
test -d "$prefix/drive_c/windows/system32"
(cd "$prefix/drive_c/windows/system32" && sha256sum -c "$scratch/dlls-$version.sha256")
output="$scratch/$version-$adapter"
mkdir -- "$output"
mkdir -- "$output/dump"
install -m 755 "$exe" "$output/larp.exe"
cd "$output"

env -u DISPLAY -u WAYLAND_DISPLAY -u VK_ICD_FILENAMES -u VK_ADD_DRIVER_FILES \
    -u VKD3D_SHADER_OVERRIDE -u DXVK_CONFIG_FILE \
    WINEPREFIX="$prefix" WINEDEBUG=-all,+loaddll \
    WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d' \
    VK_DRIVER_FILES="$icd" \
    VKD3D_CONFIG= VKD3D_DEBUG=info VKD3D_SHADER_CACHE=0 \
    VKD3D_SHADER_DUMP_PATH="$output/dump" \
    MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0 \
    DXVK_LOG_LEVEL=info DXVK_CONFIG='dxgi.hideNvidiaGpu = False' \
    PRECISE_MAD_ROOT="Z:$inputs" PRECISE_MAD_RESULTS="Z:$output/readback.tsv" PRECISE_MAD_VENDOR="$pci" \
    timeout --kill-after=5s 35s "$proton_files/bin/wine" "$output/larp.exe" \
    emit::buffer_tests::gpu::precise_mad::readback_dxc_precise_mad --exact --ignored --nocapture \
    > "$output/console.log" 2>&1
test -s "$output/readback.tsv"
rg -i 'info:  Game:|vkd3d-proton - build:|^ADAPTER |system32.*d3d12core.dll.*native' "$output/console.log"
