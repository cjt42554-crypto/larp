#!/usr/bin/env bash
set -euo pipefail

if (( $# != 3 )); then
    echo 'Usage: bash reproduce.sh <local-larp-git-repo> <batched-sendprep.rs> <output-directory>' >&2
    exit 2
fi

package_dir=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$1
source=$2
out=$3
mkdir -p -- "$out"
scratch=$(mktemp -d "$out/conditional-build.XXXXXX")
cleanup() {
    for artifact in probe.rs generated.rs conditional-reads.patch conditional-reads-empty-guard.patch tests counts native mutant mutation.out; do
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

cp -- "$package_dir/probe.rs" "$scratch/"
python3 "$package_dir/extract.py" "$source" "$scratch" --repo "$repo"
for patch in conditional-reads.patch conditional-reads-empty-guard.patch; do
    cmp -- "$package_dir/$patch" "$scratch/$patch"
done

"${compiler[@]}" --test "$scratch/probe.rs" -o "$scratch/tests"
"${pin[@]}" "$scratch/tests" --test-threads=1 --nocapture > "$out/test.log"

"${compiler[@]}" --cfg join_metrics "$scratch/probe.rs" -o "$scratch/counts"
"${pin[@]}" "$scratch/counts" > "$out/counts.tsv"

"${compiler[@]}" "$scratch/probe.rs" -o "$scratch/native"
"${pin[@]}" "$scratch/native" > "$out/native.tsv"

printf 'mutation\tresult\tcase\n' > "$out/mutations.tsv"
for mutation in inspect-only-last-suffix-list omit-retry-read-delta gate-owner-data-as-well always-build-reads; do
    case "$mutation" in
        inspect-only-last-suffix-list)
            test_case=respects_writes_in_the_middle_of_the_suffix
            expected='write in middle of suffix then removed boundaries'
            ;;
        omit-retry-read-delta)
            test_case=collects_both_old_reads_and_the_retry_slice_when_writes_remain
            expected='retry reader 4 boundaries'
            ;;
        gate-owner-data-as-well)
            test_case=retains_cross_owner_hazard_without_suffix_title_writes
            expected='owner hazard without title writes boundaries'
            ;;
        always-build-reads)
            test_case=omits_reads_in_tiny_and_dense_fill_only_cuts
            expected='tiny fill reads at 1'
            ;;
    esac
    python3 "$package_dir/extract.py" "$source" "$scratch" --repo "$repo" --mutation "$mutation"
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
