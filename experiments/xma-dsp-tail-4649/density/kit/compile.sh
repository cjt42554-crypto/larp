#!/usr/bin/env bash
# Compile the prepared projects in isolated target folders.
set -euo pipefail
projects=$(realpath -e "${1:?prepared projects}")
out=$(realpath -m "${2:?new binary folder}")
target=${3:-}
opts=()
suffix=
if [[ "$target" != "" ]];then
    opts+=(--target "$target")
    if [[ "$target" == *windows* ]];then suffix=.exe;fi
fi
mkdir "$out"
for arm in paired-split single-split single-wrapped;do
    for kind in bin tests;do
        operation=(build)
        if [[ $kind == tests ]];then operation=(test --no-run);fi
        cargo "${operation[@]}" --release --offline --message-format=json \
           --manifest-path "$projects/$arm/Cargo.toml" --target-dir "$out/$arm-target" \
           "${opts[@]}" >"$out/$arm-$kind.jsonl" 2>"$out/$arm-$kind.build" || {
            tail -8 "$out/$arm-$kind.build"
            jq -r 'select(.reason=="compiler-message" and .message.level=="error")|.message.rendered' "$out/$arm-$kind.jsonl" |head -25
            exit 1
        }
        path=$(jq -er 'select(.reason=="compiler-artifact" and .executable != null) | .executable' "$out/$arm-$kind.jsonl")
        cp "$path" "$out/$arm-$kind$suffix"
        sha256sum "$out/$arm-$kind$suffix"
    done
done
