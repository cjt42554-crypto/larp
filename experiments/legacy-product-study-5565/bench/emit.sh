#!/usr/bin/env bash
# Emit on the offline D3D translation path, then validate and inspect the containers.
set -euo pipefail
out=$(realpath -e "$1")
shift
export WINEPREFIX="$CHECK_PREFIX" WINEDEBUG=-all WINEDLLOVERRIDES="mscoree=d;mshtml=d"
export VK_DRIVER_FILES="$out/no-device.json" XDG_CACHE_HOME="$out/emit-cache" TMPDIR="$out/emit-tmp"
export RUST_MIN_STACK=33554432
mkdir -p "$TMPDIR" "$XDG_CACHE_HOME"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
unset LARP_HOST_FLOAT LARP_HOST_NVIDIA LARP_HOST_MAX_WAVE
export LEGACY_GUEST="Z:$out/guest"
cd "$out"
for arm in "$@";do
    exe="$out/$arm-larp-shader.exe"
    test -x "$exe"
    for card in radeon nvidia;do
        dest="$out/container/$arm/$card"
        mkdir -p "$dest"
        test ! -e "$dest/build.log"
        export LEGACY_OUTPUT="Z:$dest" LEGACY_CARD="$card"
        timeout --kill-after=5 300 xvfb-run -a "$LEGACY_WINE" "$exe" --test-threads=1 --nocapture --exact --ignored \
            emit::buffer_tests::gpu::chain::emit_chains >"$dest/build.log" 2>&1 || { tail -14 "$dest/build.log";exit 1; }
        grep -q 'test result: ok. 1 passed; 0 failed;' "$dest/build.log"
        for f in "$dest"/*.dxil;do
            "$CHECK_DXV" "$f" >"$f.validation" 2>&1||{ tail -7 "$f.validation";exit 1; }
            grep -Fq 'Validation succeeded.' "$f.validation"
            "$CHECK_DXC" -dumpbin "$f" >"$f.ll"
            sha256sum "$f"
        done >"$dest/containers.sha"
        test "$(wc -l < "$dest/containers.sha")" == 15
        echo "$arm $card passed"
    done
done
