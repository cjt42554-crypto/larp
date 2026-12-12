#!/usr/bin/env bash
set -euo pipefail

bundle="$(cd -- "$(dirname -- "$0")" && pwd)"
source_repo="$(cd -- "${1:?local Larp checkout}" && pwd)"
fixture="$(realpath -- "${2:?authored hex fixture}")"
output="${3:?output folder}"
mkdir -p -- "$output"
output="$(cd -- "$output" && pwd)"
export CARGO_TARGET_DIR="$output/target"
export CARGO_NET_OFFLINE=true
export CARGO_INCREMENTAL=0
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_RELEASE_DEBUG=0
export RUSTFLAGS="${XMA_RUSTFLAGS:--Ctarget-cpu=x86-64}"
revision=145c11692b41ed418526c09f40c88cd2551d57ca

if (( $# > 3 )); then
    shift 3
    arms=("$@")
else
    arms=(145c1169 06e452d9 f21a0d60 buffered 4649-exact-pcm)
fi
for name in "${arms[@]}"; do
    checkout="$output/$name"
    mkdir -- "$checkout"
    git -C "$source_repo" archive "$revision" | tar -x -C "$checkout"
    python3 -B "$bundle/prepare-worker.py" "$checkout" "$bundle/source/$name.rs" "$fixture"
    cargo +1.100.1 test --locked --offline --release -j 1 \
        --manifest-path "$checkout/tools/audio-tests/Cargo.toml" --no-run \
        --message-format=json > "$checkout/cargo.jsonl" 2> "$checkout/build.log"
    exe="$(jq -er 'select(.reason == "compiler-artifact" and .target.name == "larp_audio_tests" and .profile.test) | .executable' "$checkout/cargo.jsonl")"
    for mode in 0 1 2 3; do
        XMA_PROBE_MODE="$mode" XMA_PROBE_VALUES="$checkout/$mode.tsv" \
            timeout 20 "$exe" --ignored --exact audio::worker_rounding::decode_thread_inherits_first_submitter_mode \
            --nocapture --test-threads=1 > "$checkout/$mode.log" 2>&1
        rg -q '^test result: ok\. 1 passed;' "$checkout/$mode.log"
    done
    sha256sum "$checkout/"[0-3].tsv
done
