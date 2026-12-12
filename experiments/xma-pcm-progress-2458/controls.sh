#!/usr/bin/env bash
# Test whether both checks can detect a common defect shared by serial and parallel outputs.
set -euo pipefail
kit=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "$1")
out=$(realpath -e "$2")
export CARGO_TARGET_DIR="$out/target-native" CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0
export GIT_NO_LAZY_FETCH=1 RUST_BACKTRACE=0
for arm in invalid stalled detected;do
    python3 -B "$kit/export.py" "$repo" "$out/$arm" "$arm" |tee -a "$out/pins.tsv"
    cd "$out/$arm"
    find crates tools/audio-tests -name '*.rs' -exec touch {} +
    check=audio::tests::serial_and_two_worker_partitions_produce_identical_output
    expected=101
    case "$arm" in
        invalid) check=audio::xma_worker_tests::advance_read_dispatches_only_valid_slot_wakes;;
        stalled) expected=0;;
    esac
    file="$out/negative-$arm"
    cargo test --manifest-path tools/audio-tests/Cargo.toml --locked --offline --lib --no-run --message-format=json >"$file.jsonl" 2>"$file.build"
    exe=$(jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_audio_tests" and .profile.test and .fresh==false)|.executable' "$file.jsonl")
    code=0
    timeout 40 "$exe" --exact "$check" --test-threads=1 >"$file.log" 2>&1 || code=$?
    grep -Fxq 'running 1 test' "$file.log"
    [[ "$code" == "$expected" ]]
    if [[ "$arm" == "invalid" ]];then
        grep -Fq 'unallocated context array' "$file.log"
    elif [[ "$arm" == "detected" ]];then
        grep -Fq 'first PCM mismatch (round, slot)' "$file.log"
        grep -Fq 'Some((5, 0))' "$file.log"
    else
        grep -Fq 'test result: ok. 1 passed' "$file.log"
    fi
    printf '%s\t%s\t%s\n' "$arm" "$code" "$check" |tee -a "$out/controls.tsv"
done
