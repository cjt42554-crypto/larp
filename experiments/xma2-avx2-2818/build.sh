#!/usr/bin/env bash
set -euo pipefail

bench="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
revision=1243a7b09f00129114726d15fea8db49b944b666
if [[ -n "${VOICEBENCH_RUST_BIN:-}" ]]; then export PATH="$VOICEBENCH_RUST_BIN:$PATH"; fi
export CARGO_BUILD_JOBS=2

for variant in baseline avx2 portable; do
    checkout="$bench/$variant"
    if [[ ! -d "$checkout/.git" ]]; then
        git init -q "$checkout"
        git -C "$checkout" fetch -q --depth=1 "${1:-https://github.com/larpcity/larp.git}" "$revision"
        git -C "$checkout" checkout -q --detach FETCH_HEAD
    fi
    [[ "$(git -C "$checkout" rev-parse HEAD)" == "$revision" ]]
    case "$variant" in
        baseline) patch="" ;;
        avx2) patch="$bench/2818.diff" ;;
        portable) patch="$bench/portable.diff" ;;
    esac
    if [[ -n "$patch" ]]; then
        if git -C "$checkout" apply --check "$patch" >/dev/null 2>&1; then
            git -C "$checkout" apply "$patch"
        fi
        git -C "$checkout" apply --reverse --check "$patch"
    fi
    modules="$checkout/crates/larp-hle/src/modules"
    cp "$bench/voicebench.rs" "$modules/voicebench.rs"
    if ! rg -q '^mod voicebench;' "$modules/audio.rs"; then
        printf '\n#[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]\n#[path = "voicebench.rs"]\nmod voicebench;\n' >> "$modules/audio.rs"
    fi
    git -C "$checkout" diff --check
    CARGO_TARGET_DIR="$bench/target" cargo test --manifest-path "$checkout/tools/audio-tests/Cargo.toml" \
        --release --locked --no-run --message-format=json > "$bench/build-$variant.jsonl"
    executable="$(jq -r 'select(.reason=="compiler-artifact" and .target.name=="larp_audio_tests" and .executable!=null) | .executable' "$bench/build-$variant.jsonl")"
    test -x "$executable"
    cp "$executable" "$bench/voicebench-$variant"
done
