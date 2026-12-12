#!/usr/bin/env bash
set -euo pipefail

if (( $# != 2 )); then
    echo 'Usage: bash reproduce.sh <local-larp-git-repo> <output-directory>' >&2
    exit 2
fi

package_dir=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$1
out=$2
mkdir -p -- "$out"
scratch=$(mktemp -d "$out/prefix-build.XXXXXX")
cleanup() {
    for artifact in probe.rs generated.rs batch-only.patch batch-over-early-exit.patch tests counts diagnostic mutant mutation.out; do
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
python3 "$package_dir/extract.py" "$repo" "$scratch"
for patch in batch-only.patch batch-over-early-exit.patch; do
    cmp -- "$package_dir/$patch" "$scratch/$patch"
done

"${compiler[@]}" --test "$scratch/probe.rs" -o "$scratch/tests"
"${pin[@]}" "$scratch/tests" --test-threads=1 --nocapture > "$out/test.log"

"${compiler[@]}" --cfg join_metrics "$scratch/probe.rs" -o "$scratch/counts"
"${pin[@]}" "$scratch/counts" > "$out/counts.tsv"

for assertions in yes no; do
    "${compiler[@]}" -C debug-assertions="$assertions" "$scratch/probe.rs" -o "$scratch/diagnostic"
    "${pin[@]}" "$scratch/diagnostic" > "$out/native-$assertions.tsv"
done

printf 'mutation\tresult\tcase\n' > "$out/mutations.tsv"
for mutation in drop-old-prefix omit-retry-delta drop-write-owners; do
    case "$mutation" in
        drop-old-prefix)
            test_case=initial_prefix_includes_reads_from_before_target
            expected='copy hits early read batch_only boundaries'
            ;;
        omit-retry-delta)
            test_case=retry_includes_previously_rejected_list_and_its_writes
            expected='retry adds deferred writes batch_only boundaries'
            ;;
        drop-write-owners)
            test_case=write_owner_and_refresh_envelopes_keep_their_meaning
            expected='single refresh of same shadow batch_only boundaries'
            ;;
    esac
    python3 "$package_dir/extract.py" "$repo" "$scratch" --mutation "$mutation"
    "${compiler[@]}" --test -A unused_variables -A unused_assignments "$scratch/probe.rs" -o "$scratch/mutant"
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
