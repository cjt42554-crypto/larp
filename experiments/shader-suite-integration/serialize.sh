#!/usr/bin/env bash
set -euo pipefail
out=$(realpath -e "$1")
export WINEPREFIX="$CHECK_PREFIX" WINEDEBUG=-all WINEDLLOVERRIDES='mscoree=d;mshtml=d'
export VK_DRIVER_FILES="$out/no-gpu.json" XDG_CACHE_HOME="$out/cache-cpu" TMPDIR="$out/tmp-cpu"
mkdir "$TMPDIR" "$XDG_CACHE_HOME"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
unset LARP_HOST_FLOAT LARP_HOST_NVIDIA LARP_HOST_MAX_WAVE
export RUST_MIN_STACK=33554432
cd "$out"
for arm in emit-old-main emit-main emit-old-trial emit-trial;do
    mkdir "data-$arm"
    export EMIT_COMPARISON="Z:$out/data-$arm"
    timeout --kill-after=7 180 xvfb-run -a "$CHECK_WINE" "$out/$arm-larp-shader.exe" --test-threads=1 --nocapture \
        --ignored --exact emit::buffer_tests::gpu::writer::compare_serializers >"$arm.log" 2>&1 || { tail -10 "$arm.log";exit 1; }
    grep -Fq 'test result: ok. 1 passed; 0 failed;' "$arm.log"
    for f in "data-$arm"/*.dxil;do
        "$CHECK_DXV" "$f" >"$f.validation" 2>&1||{ tail -7 "$f.validation";exit 1; }
        grep -Fq 'Validation succeeded.' "$f.validation"
        sha256sum "$f"
    done >"$arm.hashes"
    test "$(wc -l <"$arm.hashes")" = 136
    echo "$arm 136 validated"
done
