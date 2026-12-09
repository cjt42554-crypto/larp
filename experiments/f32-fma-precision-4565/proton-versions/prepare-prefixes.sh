#!/usr/bin/env bash
set -euo pipefail

proton_files="$(realpath "${1:?usage: prepare-prefixes.sh PROTON_FILES STOCK_ARCHIVE NEW_SCRATCH}")"
stock_archive="$(realpath "${2:?stock v3.1 release archive}")"
scratch="$(realpath -m "${3:?new scratch directory}")"
mkdir -- "$scratch"

stock_digest=b85ea8219b71093a3924913dd7aae6172333dc0c069983ed510816d67f02120b
printf '%s  %s\n' "$stock_digest" "$stock_archive" | sha256sum -c -
tar --zstd -xf "$stock_archive" -C "$scratch" \
    vkd3d-proton-3.1/x64/d3d12.dll vkd3d-proton-3.1/x64/d3d12core.dll

for version in stock ge; do
    prefix="$scratch/prefix-$version"
    env -u DISPLAY -u WAYLAND_DISPLAY WINEPREFIX="$prefix" WINEDEBUG=-all \
        WINEDLLOVERRIDES='mscoree=d;mshtml=d' \
        "$proton_files/bin/wine" wineboot.exe --init > "$scratch/wineboot-$version.log" 2>&1
    windows="$prefix/drive_c/windows/system32"
    test -d "$windows"
    case "$version" in
        stock) vkd3d="$scratch/vkd3d-proton-3.1/x64" ;;
        ge) vkd3d="$proton_files/lib/wine/vkd3d-proton/x86_64-windows" ;;
    esac
    dxgi="$proton_files/lib/wine/dxvk/x86_64-windows/dxgi.dll"
    cp --remove-destination "$vkd3d/d3d12.dll" "$vkd3d/d3d12core.dll" "$dxgi" "$windows/"
    (cd "$windows" && sha256sum d3d12.dll d3d12core.dll dxgi.dll) > "$scratch/dlls-$version.sha256"
done
