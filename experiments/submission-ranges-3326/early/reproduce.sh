#!/usr/bin/env bash
set -euo pipefail

if (( $# != 2 )); then
    echo "Usage: bash reproduce.sh <local-larp-git-repo> <output-directory>" >&2
    exit 2
fi

package_dir=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$1
out=$2
scratch=$(mktemp -d)
cleanup() {
    for name in planner.rs generated.rs planner-stop.patch test test.out bench mutant-test mutant.out; do
        if [[ -f "$scratch/$name" ]]; then
            rm -- "$scratch/$name"
        fi
    done
    rmdir -- "$scratch"
}
trap cleanup EXIT
rustc_path=${RUSTC:-rustc}
pin=()
if [[ -n ${PLANNER_CPU:-} ]]; then
    pin=(taskset -c "$PLANNER_CPU")
fi

mkdir -p -- "$out"
cp -- "$package_dir/planner.rs" "$scratch/"
python3 "$package_dir/extract.py" "$repo" "$scratch"
cmp -- "$package_dir/planner-stop.patch" "$scratch/planner-stop.patch"

"${pin[@]}" "$rustc_path" --edition=2024 -O -A dead_code --test "$scratch/planner.rs" -o "$scratch/test"
"${pin[@]}" "$scratch/test" --nocapture --test-threads=1 > "$scratch/test.out"

{
    printf 'case\tbaseline_bounds\tcandidate_bounds\tbaseline_prefix_merges\tcandidate_prefix_merges\tbaseline_cut_attempts\tcandidate_cut_attempts\n'
    awk -F '\t' '$1 == "BOUNDARY" { sub(/^[^\t]*\t/, ""); print }' "$scratch/test.out"
} > "$out/boundaries.tsv"
{
    printf 'generated_cases\tsplit\tunsplit\texact_boundary_matches\n'
    awk -F '\t' '$1 == "MIXED" { sub(/^[^\t]*\t/, ""); print }' "$scratch/test.out"
} > "$out/mixed.tsv"
{
    printf 'case_index\tlists\tbaseline_bounds\tcandidate_bounds\n'
    awk -F '\t' '$1 == "GENERATED" { sub(/^[^\t]*\t/, ""); print }' "$scratch/test.out"
} > "$out/mixed-boundaries.tsv"
test "$(wc -l < "$out/boundaries.tsv")" -eq 10
test "$(wc -l < "$out/mixed.tsv")" -eq 2
test "$(wc -l < "$out/mixed-boundaries.tsv")" -eq 1025

"${pin[@]}" "$rustc_path" --edition=2024 -O -A dead_code "$scratch/planner.rs" -o "$scratch/bench"
"${pin[@]}" "$scratch/bench" > "$out/timings.tsv"

printf 'mutation\tresult\tfirst_failing_boundary_case\n' > "$out/mutations.tsv"
for mutation in omit-terminal-boundary stop-after-first-rejection; do
    case "$mutation" in
        omit-terminal-boundary) expected='accepted first try' ;;
        stop-after-first-rejection) expected='accepted second try' ;;
    esac
    python3 "$package_dir/extract.py" "$repo" "$scratch" --mutation "$mutation"
    "${pin[@]}" "$rustc_path" --edition=2024 -O -A dead_code --test "$scratch/planner.rs" -o "$scratch/mutant-test"
    if "${pin[@]}" "$scratch/mutant-test" --nocapture --exact exact_bounds_and_cut_attempt_controls > "$scratch/mutant.out" 2>&1; then
        printf 'Mutation unexpectedly passed: %s\n' "$mutation" >&2
        exit 1
    fi
    if ! awk -v case_name="$expected proposal" 'index($0, case_name) { found = 1 } END { exit !found }' "$scratch/mutant.out"; then
        cat -- "$scratch/mutant.out" >&2
        exit 1
    fi
    printf '%s\trejected\t%s\n' "$mutation" "$expected" >> "$out/mutations.tsv"
done

cat "$out/boundaries.tsv" "$out/mixed.tsv" "$out/mutations.tsv" "$out/timings.tsv"
