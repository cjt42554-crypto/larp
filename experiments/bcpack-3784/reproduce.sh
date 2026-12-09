#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -sm)" != 'Linux x86_64' || $# -ne 1 ]]; then
    printf 'Usage on x86-64 Linux: bash reproduce.sh NEW_RESULTS_DIRECTORY\n' >&2
    exit 2
fi

rustc_bin=${RUSTC:-rustc}
qemu_bin=${QEMU_X86_64:-qemu-x86_64}
command -v "$rustc_bin" >/dev/null
command -v "$qemu_bin" >/dev/null
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
results_dir=$(realpath -m -- "$1")
if [[ -e "$results_dir" ]]; then
    printf 'Results path already exists: %s\n' "$results_dir" >&2
    exit 2
fi
build_dir=$(mktemp -d)
trap 'rm -rf -- "$build_dir"' EXIT
cd -- "$build_dir"
cp -- "$script_dir/compare.rs" .
mkdir main pr1859 pr3784 darner

larp=https://raw.githubusercontent.com/larpcity/larp
main=1243a7b09f00129114726d15fea8db49b944b666
pr1859=1337c66e2f4d2076d73fd3a7ef5f04297f550e5b
pr3784=6fc8cef33cad8ab008591ba67d722c42e1117040
darner=https://git.gtahub.st/TrustNo1/Darner/raw/commit/35006bc3fe3f91c875658a7f5ac97fb285a7b844
source_dir=crates/larp-formats/src

fetch() {
    curl --fail --silent --show-error --location --retry 2 --retry-delay 1 \
        --connect-timeout 10 --max-time 60 --proto '=https' --proto-redir '=https' \
        --output "$2" "$1"
}

for pair in "main:$main" "pr1859:$pr1859" "pr3784:$pr3784"; do
    subdir=${pair%%:*}
    revision=${pair#*:}
    fetch "$larp/$revision/$source_dir/bcpack.rs" "$subdir/bcpack.rs"
    fetch "$larp/$revision/$source_dir/bcpack-tables.bin" "$subdir/bcpack-tables.bin"
done
fetch "$larp/$pr1859/$source_dir/bcpack_bc2_tables.rs" pr1859/bcpack_bc2_tables.rs
fetch "$larp/$pr1859/crates/larp-formats/tests/fixtures/bcpack.txt" pr1859/bcpack.txt
for format in {1..7}; do
    fetch "$darner/crates/darner-formats/src/bcpack_goldens/bc$format.rs" "darner/bc$format.rs"
done
fetch https://static.crates.io/crates/fast-bcpack/fast-bcpack-0.1.2.crate fast-bcpack-0.1.2.crate
sha256sum -c "$script_dir/sources.sha256"
tar -xf fast-bcpack-0.1.2.crate

CARGO_PKG_VERSION=0.1.2 "$rustc_bin" --edition=2021 -O --crate-name fast_bcpack \
    --crate-type=rlib fast-bcpack-0.1.2/src/lib.rs -o libfast_bcpack.rlib
"$rustc_bin" --edition=2024 -O --extern fast_bcpack=libfast_bcpack.rlib compare.rs -o compare

unset LARP_BCPACK_OLD_BC7
./compare native > records.tsv
"$qemu_bin" -cpu max,avx2=on ./compare qemu-avx2-on >> records.tsv
"$qemu_bin" -cpu max,avx2=off ./compare qemu-avx2-off >> records.tsv

mkdir -p -- "$results_dir"
table() {
    local record=$1 filename=$2 header=$3
    {
        printf '%s\n' "$header"
        awk -v record="$record" -F '\t' '$1 == record { sub(/^[^\t]*\t/, ""); print }' records.tsv
    } > "$results_dir/$filename"
}

table features features.tsv $'run\tavx2\tbmi1\tpopcnt\tlzcnt'
table hashes conformance.tsv $'run\tdecoder\tformat\tfixture_rows\tmatched\trefused\thash_mismatch\tunique_matched\tunique_refused\tunique_hash_mismatch\twarm_matches_allocating'
table bytes raw-blocks.tsv $'run\tdecoder\tformat\tfixture\tdecoded_bytes\tstatus'
table allocations warm-allocations.tsv $'run\tdecoder\tformat\tfixture\tdecoded_bytes\twarm_repeats\theap_calls\trequested_bytes'
{
    printf 'tool\tversion\n'
    printf 'rustc\t%s\n' "$("$rustc_bin" --version)"
    printf 'qemu\t%s\n' "$("$qemu_bin" --version | awk 'NR == 1')"
    printf 'system\t%s\n' "$(uname -sm)"
} > "$results_dir/environment.tsv"
printf 'Results written to %s\n' "$results_dir"
