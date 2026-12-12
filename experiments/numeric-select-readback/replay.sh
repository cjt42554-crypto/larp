#!/usr/bin/env bash
# Recreate the synthetic programs, then run each device and suite separately.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
phase=$1
repo=$(realpath -e "$2")
out=$(realpath -m "$3")
mkdir -p "$out"
cd "$here"
export CARGO_NET_OFFLINE=true CARGO_INCREMENTAL=0 CARGO_PROFILE_RELEASE_DEBUG=0
widths() {
    if [[ $1 == radeon ]];then
        export SELECT_DEVICE='Found device: AMD .*RADV' SELECT_ICD="$RADEON_DRIVER"
        pairs=3232,6432,6464
    else
        export SELECT_DEVICE='Found device: NVIDIA .*5060' SELECT_ICD="$NVIDIA_DRIVER"
        pairs=3232,6432
    fi
}
case "$phase" in
    build)
        python3 -B probe.py >"$out/direct-input.txt"
        python3 -B consumer/probe.py >"$out/consumer-input.txt"
        cmp encoded.txt "$out/direct-input.txt"
        cmp consumer/encoded.txt "$out/consumer-input.txt"
        python3 -B build.py "$repo" "$out" base-debug base-opt fixed-debug fixed-opt >"$out/initial.tsv"
        python3 -B consumer/build.py "$repo" "$out" stage1-debug stage1-opt before-opt \
            complete-debug complete-opt clean-debug retest-opt clean-opt body-debug >"$out/core.tsv"
        python3 -B consumer/build.py "$repo" "$out" linear-debug linear-opt >"$out/additional.tsv"
        ;;
    direct)
        for card in radeon nvidia;do
            widths "$card"
            for role in base-1 fixed-1 fixed-2 base-2 base-3 fixed-3 debug-1;do
                program=fixed-opt
                names=root,copy,compare,tracked,number,high
                case "$role" in
                    base-*) program=base-opt;names=root,copy,compare,number,high;;
                    debug-*) program=fixed-debug;;
                esac
                bash run.sh "$out/$program-larp-shader.exe" "$out/$card-$role" "$card" "$names" "$pairs" 64,128
            done
        done
        ;;
    consumers)
        for version in stage1-opt before-opt complete-opt complete-debug linear-debug linear-opt;do
            names=$(cd consumer && python3 -B -c 'import sys,capture;print(",".join(capture.manifest(sys.argv[1])))' "$version")
            for card in nvidia radeon;do
                widths "$card"
                for rep in 1 2;do
                    bash consumer/run.sh "$out/$version-larp-shader.exe" "$out/large-$card-$version-$rep" \
                        "$card" "$names" "$pairs" 64,128
                done
            done
        done
        ;;
    suites)
        for card in nvidia radeon;do
            widths "$card"
            bash consumer/suite.sh "$out" "$card-final-read" retest-opt clean-opt clean-debug
            bash consumer/suite.sh "$out" "$card-finish" body-debug clean-debug
        done
        ;;
    collect)
        python3 -B observe.py "$out" "$out/initial" "$DXV"
        python3 -B consumer/capture.py "$out" "$out/core" "$DXV" "$out/core.tsv"
        python3 -B consumer/suites.py "$out" "$out/core"
        python3 -B consumer/capture.py --linear "$out" "$out/additional" "$DXV" "$out/additional.tsv"
        for file in reads shaders;do cmp "results/$file.tsv" "$out/initial/$file.tsv";done
        for file in before-opt stage1-opt complete-opt complete-debug programs gpu-test windows;do
            cmp "consumer/results/$file.tsv" "$out/core/$file.tsv"
        done
        for file in linear-opt linear-debug programs;do cmp "consumer/linear/$file.tsv" "$out/additional/$file.tsv";done
        ;;
    *) echo "expected build, direct, consumers, suites or collect" >&2;exit 2;;
esac
