#!/usr/bin/env bash
set -euo pipefail

scratch="$1"
wine="$2"
withheld="$3"
[[ "$DISPLAY" =~ ^:[0-9]+$ && -f "$XAUTHORITY" ]]
xdpyinfo >/dev/null
cd -- "$scratch/runtime"
env_for_wine=(
    env -i "PATH=$PATH" "HOME=$scratch/home" "DISPLAY=$DISPLAY" "XAUTHORITY=$XAUTHORITY"
    "LANG=C.UTF-8" "WINEPREFIX=$scratch/prefix" WINEARCH=win64 WINEDEBUG=-all
    'WINEDLLOVERRIDES=mscoree=d;mshtml=d;winewayland.drv=d'
    LARP_FOCUS_ISOLATED_DESKTOP=private-xvfb LARP_IME_DETACH=0 LARP_CONTROLS=pad
    LARP_FOCUS_POST_DISPATCH=1 "LARP_FOCUS_WITHHOLD_ENTER=$withheld"
)
wineserver="$(dirname -- "$wine")/wineserver"
stop_wine() {
    "${env_for_wine[@]}" "$wineserver" -k >/dev/null 2>&1 || true
    "${env_for_wine[@]}" "$wineserver" -w >/dev/null 2>&1 || true
}
trap stop_wine EXIT
timeout 75s "${env_for_wine[@]}" "$wine" wineboot -u > boot.log 2>&1
vkd3d="$(dirname -- "$wine")/../lib/vkd3d/x86_64-windows"
for dll in libvkd3d-shader-1.dll libvkd3d-utils-1.dll libvkd3d-1.dll; do
    install_to="$scratch/prefix/drive_c/windows/system32/$dll"
    if [[ -f "$vkd3d/$dll" && ! -e "$install_to" ]]; then
        ln -s -- "$(realpath -- "$vkd3d/$dll")" "$install_to"
    fi
done
timeout 30s "${env_for_wine[@]}" "$wine" "$scratch/output/witness.exe" \
    --ignored --exact --nocapture --test-threads=1 \
    modules::gameinput::input_focus_witness::isolated_win32_keyboard_focus > witness.log 2>&1
rg -q 'test result: ok\. 1 passed' witness.log
