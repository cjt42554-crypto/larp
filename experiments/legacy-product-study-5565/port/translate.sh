#!/usr/bin/env bash
set -euo pipefail
out=$(realpath -e "$1")
dir=$(realpath -m "$2")
shift 2
mkdir "$dir"
export WINEPREFIX="$CHECK_PREFIX" WINEDEBUG=-all WINEDLLOVERRIDES="mscoree=d;mshtml=d"
export VK_DRIVER_FILES="$dir/no-device.json" XDG_CACHE_HOME="$dir/cache" TMPDIR="$dir/tmp"
mkdir "$TMPDIR" "$XDG_CACHE_HOME"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
unset LARP_HOST_FLOAT LARP_HOST_NVIDIA LARP_HOST_MAX_WAVE
test -x "$CHECK_DXV"
cd "$dir"
for name in "$@";do
    mkdir "$name"
    path=$(printf '%s' "$dir/$name" |tr / '\\')
    export PR5565_DXIL_DIR="Z:$path"
    exe="$out/probe-$name-larp-shader.exe"
    if [[ "$name" == keyed ]];then exe="$out/keyed-larp-shader.exe";fi
    timeout --kill-after=6 105 xvfb-run -a "$LEGACY_WINE" "$exe" --test-threads=1 --nocapture --exact --ignored \
        emit::buffer_tests::gpu::host_float_tests::strict_legacy_mul::translation_only_profiles >"$name.log" 2>&1 || { tail -9 "$name.log";exit 1; }
    grep -q 'test result: ok. 1 passed;' "$name.log"
    for file in "$name"/*.dxil;do
        "$CHECK_DXV" "$file" >"$file.validation" 2>&1||{ tail -8 "$file.validation";exit 1; }
        grep -Fq "Validation succeeded." "$file.validation"
        sha256sum "$file"
    done >"$name.hashes"
    wc -l "$name.hashes"
done
