#!/usr/bin/env bash
# Build one library test image per input, preserving the compiler diagnostics and payload digests.
set -euo pipefail
out=$(realpath -e "$1")
unit=$2
shift 2
export CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0
export CARGO_TARGET_DIR="$out/target" TMPDIR="$out/tmp"
mkdir -p "$TMPDIR"
for arm in "$@";do
    cd "$out/$arm"
    find crates/larp-{gpu,shader} -name '*.rs' -exec touch {} +
    f="$out/$arm-$unit"
    cargo test --locked --offline --lib --target x86_64-pc-windows-gnu -j 3 -p "$unit" --no-run --message-format=json >"$f.jsonl" 2>"$f.build" || {
        tail -6 "$f.build"
        jq -r 'select(.reason=="compiler-message" and .message.level=="error")|.message.rendered' "$f.jsonl" |head -35
        exit 1
    }
    exe=$(jq -er --arg name "${unit//-/_}" 'select(.reason=="compiler-artifact" and .target.name==$name and .profile.test and .fresh==false)|.executable' "$f.jsonl")
    cp "$exe" "$f.exe"
    (cd "$out";sha256sum "$arm-$unit.exe")
done
