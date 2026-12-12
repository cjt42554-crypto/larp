#!/usr/bin/env bash
set -euo pipefail

kit=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
arms=(base guarded direct integer cross)
probe_arms=(probe-base probe-guarded probe-direct probe-integer probe-cross)

usage() {
    cat >&2 <<'USAGE'
Usage
  bash reproduce.sh verify [RESULTS]
  bash reproduce.sh stage REPO OUT
  bash reproduce.sh build OUT
  bash reproduce.sh readback OUT
  bash reproduce.sh translate OUT
  bash reproduce.sh cache OUT
  bash reproduce.sh collect OUT
USAGE
    exit 2
}

resolve_input() {
    local name=$1 value
    value=${!name:-}
    if [[ -z "$value" ]]; then
        printf 'Set %s before running this phase.\n' "$name" >&2
        exit 2
    fi
    value=$(realpath -e -- "$value")
    export "$name=$value"
}

phase=${1:-}
[[ -n "$phase" ]] || usage
shift

case "$phase" in
    verify)
        [[ $# -le 1 ]] || usage
        exec python3 -B "$kit/verify.py" "${1:-$kit/results}"
        ;;
    stage)
        [[ $# -eq 2 ]] || usage
        repo=$(realpath -e -- "$1")
        out=$(realpath -m -- "$2")
        mkdir -- "$out"
        python3 -B "$kit/probes.py" "$repo" "$out" guarded "${probe_arms[@]}"
        python3 -B "$kit/key-setup.py" "$repo" "$out"
        ;;
    build|readback|translate|cache|collect)
        [[ $# -eq 1 ]] || usage
        out=$(realpath -e -- "$1")
        ;;
    *)
        usage
        ;;
esac

case "$phase" in
    build)
        bash "$kit/build.sh" "$out" larp-shader "${probe_arms[@]}" keyed
        bash "$kit/build.sh" "$out" larp-gpu keyed unkeyed
        ;;
    readback)
        for name in LEGACY_WINE LEGACY_PREFIX RADEON_DRIVER NVIDIA_DRIVER; do
            resolve_input "$name"
        done
        for replicate in readback readback2 readback3; do
            bash "$kit/readback.sh" "$out" "$out/$replicate" "${arms[@]}"
        done
        ;;
    translate)
        for name in LEGACY_WINE CHECK_PREFIX CHECK_DXV; do
            resolve_input "$name"
        done
        bash "$kit/translate.sh" "$out" "$out/dumps" "${arms[@]}"
        bash "$kit/translate.sh" "$out" "$out/profile-export" keyed
        ;;
    cache)
        resolve_input LEGACY_WINE
        resolve_input CHECK_PREFIX
        xvfb-run -a python3 -B "$kit/cache-check.py" "$out" "$out/key-replay"
        ;;
    collect)
        results="$out/replayed-results"
        mkdir -- "$results"
        python3 -B "$kit/collect.py" "$out" "$results"
        python3 -B "$kit/verify.py" "$results"
        ;;
esac
