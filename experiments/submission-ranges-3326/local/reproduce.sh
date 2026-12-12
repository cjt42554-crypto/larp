#!/usr/bin/env bash
set -euo pipefail

if (( $# != 3 )); then
    echo 'Usage: bash reproduce.sh <local-larp-git-repo> <directory-with-release-probe-assets> <output-directory>' >&2
    exit 2
fi

package_dir=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$1
assets=$2
out=$3
mkdir -p -- "$out"
scratch=$(mktemp -d "$out/local-dedup-build.XXXXXX")
cleanup() {
    for artifact in probe.rs oracle.rs generated.rs tests counts mutant mutation.out; do
        if [[ -f "$scratch/$artifact" ]]; then
            rm -- "$scratch/$artifact"
        fi
    done
    rmdir -- "$scratch"
}
trap cleanup EXIT

pin=()
if [[ -n ${PLANNER_CPU:-} ]]; then
    pin=(taskset -c "$PLANNER_CPU")
fi
rustc_path=${RUSTC:-rustc}
compiler=("${pin[@]}" "$rustc_path" --edition=2024 -O -A dead_code)

cp -- "$package_dir/probe.rs" "$package_dir/oracle.rs" "$scratch/"
python3 "$package_dir/extract.py" "$repo" "$assets" "$scratch"
"${compiler[@]}" --test "$scratch/probe.rs" -o "$scratch/tests"
"${pin[@]}" "$scratch/tests" --test-threads=1 --nocapture > "$out/test.log"

"${compiler[@]}" --cfg join_metrics "$scratch/probe.rs" -o "$scratch/counts"
"${pin[@]}" "$scratch/counts" > "$out/counts.tsv"
awk -F '\t' 'NR == 1 || $3 == "all"' "$out/counts.tsv" > "$out/summary.tsv"

printf 'mutation\tresult\tcase\n' > "$out/mutations.tsv"
for mutation in ignore-owner-boundary erase-owner-id split-adjacent-addresses split-adjacent-owner-ranges update-discarded-entry admit-empty-owner-ranges; do
    case "$mutation" in
        ignore-owner-boundary)
            test_case=overlapping_writes_of_two_owners_block_same_owner_refresh
            expected='two owners overlap same-owner refresh boundaries'
            ;;
        erase-owner-id)
            test_case=write_owner_and_refresh_envelopes_keep_their_meaning
            expected='single refresh of same shadow boundaries'
            ;;
        split-adjacent-addresses)
            test_case=oracle::coalesces_adjacent_address_intervals
            expected='adjacent address in-place'
            ;;
        split-adjacent-owner-ranges)
            test_case=oracle::coalesces_adjacent_intervals_per_owner
            expected='adjacent same owner in-place'
            ;;
        update-discarded-entry)
            test_case=oracle::keeps_longer_overlap_with_identical_start
            expected='retained element grows in-place'
            ;;
        admit-empty-owner-ranges)
            test_case=oracle::drops_empty_and_reversed_intervals
            expected='invalid intervals in-place'
            ;;
    esac
    python3 "$package_dir/extract.py" "$repo" "$assets" "$scratch" --mutation "$mutation"
    "${compiler[@]}" --test -A unused_variables "$scratch/probe.rs" -o "$scratch/mutant"
    if "${pin[@]}" "$scratch/mutant" --exact "$test_case" > "$scratch/mutation.out" 2>&1; then
        printf 'Mutation unexpectedly passed: %s\n' "$mutation" >&2
        exit 1
    fi
    if ! awk -v case_name="$expected" 'index($0, case_name) { found = 1 } END { exit !found }' "$scratch/mutation.out"; then
        cat -- "$scratch/mutation.out" >&2
        exit 1
    fi
    printf '%s\trejected\t%s\n' "$mutation" "$test_case" >> "$out/mutations.tsv"
done

cat -- "$out/mutations.tsv"
