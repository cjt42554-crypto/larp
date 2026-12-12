#!/usr/bin/env bash
# Rebuild the upstream snapshots on the measurement compiler and the test patches on the repository pin.
set -euo pipefail
repo=$(realpath -e "$1")
out=$(realpath -m "$2")
kit=$(cd "$(dirname "$0")" && pwd)
mkdir "$out"
: "${XMA_WINEPREFIX:?choose a disposable Wine prefix}"
: "${QEMU_X86_64:?supply the path to qemu-x86_64}"
: "${BENCH_CPU:?select one online logical CPU}"
export GIT_NO_LAZY_FETCH=1 BENCH_CPU
mkdir "$out/clean" "$out/candidate" "$out/result"
cd "$kit"
sha256sum --check --quiet SHA256SUMS
set_rust() {
    export RUSTUP_HOME="$1" RUSTUP_TOOLCHAIN="$2"
    rustc --version |grep -F "rustc $2 "
}
stage() {
    dest="$1"
    shift
    for arm in "$@";do
        python3 -B export.py "$repo" "$out/$dest/$arm" "$arm" |tee -a "$out/$dest/pins.tsv"
    done
}
home=${RUSTUP_HOME:-$HOME/.rustup}
set_rust "${XMA_MEASUREMENT_HOME:-$home}" 1.100.1
stage clean main worker simd both oldsimd
bash suites.sh "$out/clean" native main worker simd both oldsimd
bash suites.sh "$out/clean" windows main worker simd both
bash no-avx2.sh "$out/clean" clean
bash bench.sh "$out/clean"
python3 -B timings.py "$out/clean/bench" "$out/result"
python3 -B fixtures/check.py "$repo" "$out/fixtures"
for file in fixtures/evidence/*;do cmp "$file" "$out/fixtures/${file##*/}";done
set_rust "${XMA_PINNED_HOME:-$home}" 1.98.1
stage candidate worker progress test stack
bash suites.sh "$out/candidate" native worker progress test stack
bash controls.sh "$repo" "$out/candidate"
bash no-avx2.sh "$out/candidate" candidate
python3 -B boundaries.py "$repo" "$out/candidate/frontiers"
bash suites.sh "$out/candidate" windows worker progress test stack
python3 -B report.py "$out/clean" "$out/candidate" "$out/result"
for file in sources controls boundaries scalar;do cmp "reference/$file.tsv" "$out/result/$file.tsv";done
cut -f1-7 "$out/result/suites.tsv" >"$out/selected.tsv"
cut -f1-7 reference/suites.tsv | cmp - "$out/selected.tsv"
