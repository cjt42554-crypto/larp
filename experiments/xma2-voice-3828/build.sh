#!/usr/bin/env bash
set -euo pipefail

bench="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
prdiff="$bench/cursor.patch"
revision=1bbec0a446d84ba36a2e0188c6ca087e0955fab9
if [[ -n "${VOICEBENCH_RUST_BIN:-}" ]]; then export PATH="$VOICEBENCH_RUST_BIN:$PATH"; fi
export CARGO_BUILD_JOBS=2

for variant in baseline cursor; do
    checkout="$bench/$variant"
    if [[ ! -d "$checkout/.git" ]]; then
        git clone -q --no-checkout "${1:-https://github.com/larpcity/larp.git}" "$checkout"
        git -C "$checkout" checkout -q --detach "$revision"
    fi
    [[ "$(git -C "$checkout" rev-parse HEAD)" == "$revision" ]]
    if [[ "$variant" == cursor ]]; then
        if git -C "$checkout" apply --check "$prdiff" >/dev/null 2>&1; then
            git -C "$checkout" apply "$prdiff"
        fi
        git -C "$checkout" apply --reverse --check "$prdiff"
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
