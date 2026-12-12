#!/usr/bin/env bash
# Fresh processes in balanced old/new order. The checked-in test alternates scalar and SIMD internally.
set -euo pipefail
out=$(realpath -e "$1")
export CARGO_TARGET_DIR="$out/target-bench" CARGO_INCREMENTAL=0
export WINEPREFIX="$XMA_WINEPREFIX" WINEDEBUG=-all WINEDLLOVERRIDES='mscoree=d;mshtml=d' VK_DRIVER_FILES="$out/no-device.json"
export TMPDIR="$out/tmp-bench" XDG_CACHE_HOME="$out/cache-bench"
mkdir "$TMPDIR" "$XDG_CACHE_HOME" "$out/bench"
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
for arm in oldsimd simd;do
    cd "$out/$arm"
    for platform in native windows;do
        file="$out/bench/$platform-$arm"
        opts=()
        if [[ "$platform" == windows ]];then opts=(--target x86_64-pc-windows-gnu);fi
        touch crates/larp-formats/src/{lib,xma}.rs
        cargo test --locked --offline --release --lib -p larp-formats -j 2 --no-run --message-format=json "${opts[@]}" >"$file.jsonl" 2>"$file.build"
        exe=$(jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_formats" and .profile.test and .fresh==false)|.executable' "$file.jsonl")
        if [[ "$platform" == windows ]];then cp "$exe" "$file.exe";else cp "$exe" "$file.bin";fi
    done
done
cd "$out/bench"
sha256sum *.exe *.bin >builds.txt
for n in 1 2 3 4 5 6;do
    for platform in native windows; do
        if ((n % 2));then order=(oldsimd simd);else order=(simd oldsimd);fi
        for arm in "${order[@]}";do
            file="$platform-$arm-$n"
            cmd=("./$platform-$arm.bin")
            if [[ "$platform" == windows ]];then cmd=(xvfb-run -a "${XMA_WINE:-wine}" "./$platform-$arm.exe");fi
            timeout --kill-after=6 240 taskset -c "${BENCH_CPU:-0}" "${cmd[@]}" --test-threads=1 --exact --ignored \
                xma::tests::xma_avx2_vs_scalar_bench --nocapture >"$file.log" 2>&1 || { tail "$file.log";exit 1; }
            grep -Fq 'test result: ok. 1 passed; 0 failed;' "$file.log"
            test "$(grep -c 'XMA2 .*median 5x20000' "$file.log")" = 2
            echo "$file ok"
        done
    done
done
