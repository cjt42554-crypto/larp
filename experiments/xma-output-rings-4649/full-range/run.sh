#!/usr/bin/env bash
set -euo pipefail

bundle=$(cd "$(dirname "$0")" && pwd)
source=${1:---embedded}
mode=${2:-probe}
rustc=${RUSTC:?path to an installed rustc executable}
case "$mode" in probe|full) ;; *) printf 'Use probe or full.\n' >&2; exit 2 ;; esac
pin=()
if [[ -n ${XMA_CPU:-} ]]; then
    pin=(taskset -c "$XMA_CPU")
fi

out=${XMA_OUTPUT_DIR:-$bundle/out}
mkdir -p "$out"
out=$(cd "$out" && pwd)
export XMA_GENERATED="$out"
if [[ $source == --embedded ]]; then
    cp "$bundle/arms.rs" "$bundle/source-sha256.tsv" "$out/"
else
    source_dir=$(cd "$source" && pwd)
    "${pin[@]}" python3 "$bundle/extract.py" "$source_dir" "$out/arms.rs" > "$out/source-sha256.tsv"
fi
"${pin[@]}" nice -n 10 "$rustc" --edition 2024 -C opt-level=3 -C target-feature=+avx2 \
    "$bundle/exhaustive.rs" -o "$out/exhaustive"
if [[ $mode == full ]]; then
    timeout -s TERM "${XMA_MAX_TIME:-110s}" "${pin[@]}" nice -n 10 "$out/exhaustive" full
else
    "${pin[@]}" nice -n 10 "$out/exhaustive" probe
fi
