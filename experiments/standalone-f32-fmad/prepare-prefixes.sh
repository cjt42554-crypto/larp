#!/usr/bin/env bash
set -euo pipefail

proton_files="$(realpath "${1:?usage: prepare-prefixes.sh PROTON_FILES VKD3D_3_2_ARCHIVE NEW_DIRECTORY [VKD3D_3_1_ARCHIVE]}")"
archive_v32="$(realpath "${2:?official v3.2 archive}")"
target="$(realpath -m "${3:?new directory}")"
mkdir -- "$target"

printf '%s  %s\n' 48c7bec7ce0846d045d97998a66a9d1a34bc7643ef6dae75a3cb81e810d08d9b "$archive_v32" | sha256sum -c -
tar --zstd -xf "$archive_v32" -C "$target" vkd3d-proton-3.2/x64/{d3d12,d3d12core}.dll
versions=(v32 ge)
if [[ -n "${4:-}" ]]; then
    archive_v31="$(realpath "$4")"
    printf '%s  %s\n' b85ea8219b71093a3924913dd7aae6172333dc0c069983ed510816d67f02120b "$archive_v31" | sha256sum -c -
    tar --zstd -xf "$archive_v31" -C "$target" vkd3d-proton-3.1/x64/{d3d12,d3d12core}.dll
    versions+=(v31)
fi

for version in "${versions[@]}"; do
    prefix="$target/prefix-$version"
    env -u DISPLAY -u WAYLAND_DISPLAY WINEPREFIX="$prefix" WINEDEBUG=-all \
        WINEDLLOVERRIDES='mscoree=d;mshtml=d' \
        "$proton_files/bin/wine" wineboot.exe --init > "$target/wineboot-$version.log" 2>&1
    system32="$prefix/drive_c/windows/system32"
    test -d "$system32"
    case "$version" in
        v32) source="$target/vkd3d-proton-3.2/x64" ;;
        ge) source="$proton_files/lib/wine/vkd3d-proton/x86_64-windows" ;;
        v31) source="$target/vkd3d-proton-3.1/x64" ;;
    esac
    dxgi="$proton_files/lib/wine/dxvk/x86_64-windows/dxgi.dll"
    cp --remove-destination "$source/d3d12.dll" "$source/d3d12core.dll" "$dxgi" "$system32/"
    (cd "$system32" && sha256sum d3d12.dll d3d12core.dll dxgi.dll) > "$target/dlls-$version.sha256"
done
