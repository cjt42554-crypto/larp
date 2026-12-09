#!/usr/bin/env bash
set -euo pipefail

proton_files="$(realpath "${1:?usage: run-wine.sh PROTON_FILES PREFIX_WORKDIR EXE DXIL_DIRECTORY INPUTS VERSION ADAPTER}")"
target="$(realpath "${2:?directory from prepare-prefixes.sh}")"
exe="$(realpath "${3:?Windows exe}")"
shaders="$(realpath "${4:?DXIL directory}")"
inputs="$(realpath "${5:?finite inputs file}")"
version="${6:?v32, ge, or v31}"
adapter="${7:?radeon or nvidia}"
case "$version" in v32|ge|v31) ;; *) exit 2 ;; esac
dxvk=()
case "$adapter" in
    radeon) pci=1002 ;;
    nvidia) pci=10de; dxvk=('DXVK_CONFIG=dxgi.hideNvidiaGpu = False') ;;
    *) exit 2 ;;
esac
icd="${FMA_ICD_DIR:-/usr/share/vulkan/icd.d}/${adapter}_icd.json"
prefix="$target/prefix-$version"
test -f "$icd"
(cd "$prefix/drive_c/windows/system32" && sha256sum -c "$target/dlls-$version.sha256")

for phase in default capture; do
    run="$target/$version-$adapter-$phase"
    mkdir -- "$run"
    dump=()
    if [[ "$phase" == capture ]]; then
        mkdir -- "$run/dump"
        dump=("VKD3D_SHADER_DUMP_PATH=$run/dump")
    fi
    (
        cd "$run"
        env -u DISPLAY -u WAYLAND_DISPLAY -u VK_ICD_FILENAMES -u VK_ADD_DRIVER_FILES \
            -u VKD3D_CONFIG -u VKD3D_SHADER_OVERRIDE -u VKD3D_SHADER_CACHE -u VKD3D_SHADER_CACHE_PATH \
            -u VKD3D_SHADER_DUMP_PATH -u VKD3D_QA_HASHES -u VKD3D_APPLICATION_NAME \
            -u DXVK_CONFIG -u DXVK_CONFIG_FILE -u MESA_SHADER_CACHE_DISABLE -u __GL_SHADER_DISK_CACHE \
            WINEPREFIX="$prefix" WINEDEBUG=-all,+loaddll \
            WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d' \
            VK_DRIVER_FILES="$icd" VKD3D_DEBUG=info DXVK_LOG_LEVEL=info "${dxvk[@]}" "${dump[@]}" \
            timeout --kill-after=5s 35s "$proton_files/bin/wine" "$exe" "Z:$shaders" "Z:$inputs" "$pci" \
            > readback.tsv 2> console.log
        test -s readback.tsv
        awk 'tolower($0) ~ /adapter |^module |vkd3d-proton - build:/' console.log
    )
done
cmp "$target/$version-$adapter-default/readback.tsv" "$target/$version-$adapter-capture/readback.tsv"
