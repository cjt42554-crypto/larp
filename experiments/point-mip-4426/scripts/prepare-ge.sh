#!/usr/bin/env bash
set -euo pipefail

files="$(realpath "${1:?usage: prepare-ge.sh GE_PROTON_FILES NEW_WINE_PREFIX}")"
prefix="$(realpath -m "${2:?new Wine prefix directory}")"
mkdir -- "$prefix"
env -u DISPLAY -u WAYLAND_DISPLAY WINEPREFIX="$prefix" WINEDEBUG=-all \
    WINEDLLOVERRIDES='mscoree=d;mshtml=d' "$files/bin/wine" wineboot.exe --init
system="$prefix/drive_c/windows/system32"
vkd3d="$files/lib/wine/vkd3d-proton/x86_64-windows"
dxvk="$files/lib/wine/dxvk/x86_64-windows"
cp --remove-destination "$vkd3d/d3d12.dll" "$vkd3d/d3d12core.dll" "$dxvk/dxgi.dll" "$system/"
cd -- "$system"
printf '%s\n' \
    'cf4b75fcfe44ecae406278fb4e2812f3d0af2b72dfc9c021c119db3518dded26  d3d12.dll' \
    '0a47f0925949d40e7eeda9be906af4186dd73fdf8fee3f8a0852e5b2311277c9  d3d12core.dll' \
    'e106c0fde6bffc5ec659d11464cf0888ae1c86cfb765e1c3c61ffffd1954d291  dxgi.dll' | sha256sum -c -
