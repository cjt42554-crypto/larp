#!/usr/bin/env bash
# Run independent phases, with new output directories for each acquisition.
set -euo pipefail
kit=$(cd -- "$(dirname -- "$0")" && pwd)
phase=$1
repo=$(realpath -e "$2")
out=$(realpath -m "$3")
mkdir -p "$out"
b="$out/bench"
p="$out/product"
fix="$out/fix"
bench_arms=(base integer guarded direct cross)
product_arms=(base source bits float add mad umin hybrid mixbits original candidate)
export GIT_NO_LAZY_FETCH=1 CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0
resolve() {
    local k=$1
    local path
    path=$(realpath -e "${!k}")
    export "$k=$path"
}
physical() {
    for env_name in LEGACY_WINE LEGACY_PREFIX RADEON_DRIVER NVIDIA_DRIVER;do resolve "$env_name";done
}
case "$phase" in
    prepare)
        mkdir "$b" "$p" "$fix"
        python3 -B "$kit/bench/stage.py" "$kit/port" "$repo" "$b" "${bench_arms[@]}"
        python3 -B "$kit/fix/stage.py" "$repo" "$fix"
        for path in "$b" "$p";do
            python3 -B "$kit/bench/guest.py" "${CLANG:-clang-21}" "$path/guest"
            cmp "$kit/bench/guest-receipts.tsv" "$path/guest/shaders.tsv"
        done
        ;;
    build)
        bash "$kit/bench/build.sh" "$b" larp-shader "${bench_arms[@]}"
        python3 -B "$kit/product/compile.py" "$repo" "$p" "${product_arms[@]}"
        bash "$kit/bench/build.sh" "$fix" larp-shader fresh tests corrected
        ;;
    emit)
        for x in LEGACY_WINE CHECK_PREFIX CHECK_DXV CHECK_DXC;do resolve "$x";done
        bash "$kit/bench/emit.sh" "$b" "${bench_arms[@]}"
        bash "$kit/bench/emit.sh" "$p" "${product_arms[@]}"
        ;;
    suites)
        physical
        unset LEGACY_FILTER
        LEGACY_ICD="$RADEON_DRIVER" LEGACY_DEVICE='Found device: AMD .*RADV' \
            bash "$kit/fix/suite.sh" "$fix" solo-amd fresh tests corrected
        LEGACY_ICD="$NVIDIA_DRIVER" LEGACY_DEVICE='Found device: NVIDIA .*5060' \
            bash "$kit/fix/suite.sh" "$fix" solo-nvidia corrected tests fresh
        python3 -B "$kit/fix/suites.py" "$fix" "$fix/results"
        ;;
    readback)
        physical
        resolve CHECK_DXC
        resolve CHECK_DXV
        for rep in 1 2 3;do
            case "$rep" in
              1) initial=(base source bits float add mad); more=(umin hybrid mixbits); pair=(original candidate);;
              2) initial=(mad bits source base add float); more=(mixbits hybrid umin); pair=(candidate original);;
              3) initial=(float add base source bits mad); more=(hybrid umin mixbits); pair=(original candidate);;
            esac
            bash "$kit/product/readback.sh" "$p" "$p/answer$rep" "${initial[@]}"
            bash "$kit/product/readback.sh" "$p" "$p/extra$rep" "${more[@]}"
            bash "$kit/product/readback.sh" "$p" "$p/exact$rep" "${pair[@]}"
            bash "$kit/fix/readback.sh" "$p" "$p/mac$rep" "${pair[@]}"
        done
        python3 -B "$kit/product/collect.py" "$p" "$p/results"
        python3 -B "$kit/product/collect.py" "$p" "$fix/results" --exact
        python3 -B "$kit/product/verify.py" "$p/results"
        python3 -B "$kit/product/verify.py" "$fix/results" --exact
        python3 -B "$kit/fix/accumulated.py" "$p" "$fix/results/accum" "${CLANG:-clang-21}"
        ;;
    time)
        physical
        for trial in legacy-bench legacy-product specialized final;do
            path=$p
            runner=base
            case "$trial" in
              legacy-bench) path=$b; series="$kit/bench/series.txt";;
              legacy-product) series="$kit/product/series.txt";;
              specialized) series="$kit/product/extra-series.txt";;
              final) series="$kit/fix/series.txt"; runner=original;;
            esac
            dest="$out/clock-$trial"
            for card in radeon nvidia;do
                bash "$kit/timing/run-series.sh" "$kit/bench/replay.sh" "$path" "$series" "$dest" "$card" "$runner"
            done
            python3 -B "$kit/timing/audit.py" collect "$dest" "$out/records-$trial" --series "$series" --captures "$dest"
            python3 -B "$kit/timing/audit.py" summary "$out/records-$trial" >"$out/$trial-program.tsv"
        done
        ;;
    trace)
        physical
        export LEGACY_ICD="$RADEON_DRIVER"
        python3 -B "$kit/isa/collect.py" --plan |while read -r trial a z kernels;do
            path=$p
            if [[ "$trial" == port ]];then path=$b;fi
            bash "$kit/isa/trace.sh" "$kit/bench/replay.sh" "$path" active "$a" "$z" "$kernels"
        done
        python3 -B "$kit/isa/collect.py" "$b" "$p" "$out/isa-capture"
        ;;
    *) echo "phase must be prepare, build, emit, suites, readback, time, or trace" >&2;exit 2;;
esac
