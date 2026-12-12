#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 ]]; then
    printf 'Usage: bash reproduce.sh NEW_RESULTS_DIRECTORY\n' >&2
    exit 2
fi

script=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
dest=$(realpath -m -- "$1")
rustc_bin=${RUSTC:-rustc}
wine_bin=${WINE:-wine}
mingw=${WIN_GNU_LINKER:-x86_64-w64-mingw32-gcc}
for required in "$rustc_bin" "$mingw" "$wine_bin" objdump; do
    command -v "$required" >/dev/null
done

mkdir -- "$dest"
cd -- "$dest"
export PATH="$(dirname -- "$(command -v "$mingw")"):$PATH"
for mode in default fma optimized; do
    flags=()
    case "$mode" in
        fma) flags=(-Ctarget-feature=+fma) ;;
        optimized) flags=(-O) ;;
    esac
    "$rustc_bin" --edition 2024 "${flags[@]}" "$script/check.rs" -o "native-$mode"
    "./native-$mode" > "native-$mode.log"
    "$rustc_bin" --edition 2024 --target x86_64-pc-windows-gnu "-Clinker=$mingw" -Clink-arg=-static \
        "-Clink-arg=-Wl,-Map,$dest/windows-$mode.map" "${flags[@]}" "$script/check.rs" -o "windows-$mode.exe"
    objdump -d "windows-$mode.exe" | sed -n '/<std_fma>:/,+8p; /<fmaf>:/,+45p; /vfmadd[0-9]*ss/p' \
        > "windows-$mode.dis"
    objdump -p "windows-$mode.exe" | awk '/DLL Name:/ || /fmaf/' > "windows-$mode.imports"
done

mkdir cache temporary data config
export XDG_CACHE_HOME="$dest/cache" XDG_DATA_HOME="$dest/data" XDG_CONFIG_HOME="$dest/config"
export WINEPREFIX=${NORM_QUOTIENT_WINEPREFIX:-"$dest/prefix"}
export WINEDLLOVERRIDES='mscoree=d;mshtml=d' WINEDEBUG=-all TMPDIR="$dest/temporary"
unset DISPLAY WAYLAND_DISPLAY
for mode in default fma optimized; do
    timeout --kill-after=5 100 "$wine_bin" "$dest/windows-$mode.exe" > "windows-$mode.log" 2> "windows-$mode.stderr"
done
for result in native-{default,fma,optimized}.log windows-{default,fma,optimized}.log; do
    printf '%s\n' "$result"
    awk 'NR==1 || /^totals/ || /^max_exact/' "$result"
done
