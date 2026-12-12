#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
kit="$(cd "$(dirname "$0")" && pwd)"
out="$(realpath -e "$1")"
export CARGO_TARGET_DIR="$out/target" CARGO_PROFILE_RELEASE_DEBUG=0 CARGO_INCREMENTAL=0
export RUSTFLAGS='-Ctarget-cpu=x86-64'
for name in forward reverse;do
    order=0
    if [[ $name == reverse ]]; then order=1; fi
    python3 -B "$kit/make-bank.py" "$out/source" "$order"
    checkout="$out/$name"
    test ! -d "$checkout"
    cp -a "$out/original" "$checkout"
    cp "$out/source/$name.rs" "$checkout/crates/larp-formats/src/xma.rs"
    modules="$checkout/crates/larp-hle/src/modules"
    sed '/^fn xma_voice_integration_bench() {/a\    xma::select_pcm_probe(\&std::env::var("VOICEBENCH_ARM").unwrap());' "$kit/voicebench.rs" > "$modules/voicebench.rs"
    printf '\n#[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]\n#[path = "voicebench.rs"]\nmod voicebench;\n' >>"$modules/audio.rs"
    manifest="$checkout/tools/audio-tests/Cargo.toml"
    if ! cargo test --locked --release -j 2 --manifest-path "$manifest" --no-run --message-format=json >"$checkout/build.jsonl" 2>"$checkout/build.log";then
       tail -9 "$checkout/build.log"
       jq -r 'select(.reason=="compiler-message" and .message.level=="error")|.message.rendered' "$checkout/build.jsonl"|head -42
       exit 1
    fi
    executable="$(jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_audio_tests" and .profile.test)|.executable' "$checkout/build.jsonl")"
    cp "$executable" "$out/bin/$name"
    (cd "$out/bin"; sha256sum "$name")
    nm --numeric-sort --demangle --print-size "$out/bin/$name" >"$checkout/symbols"
    grep -E '::variant[0-3]::append_i16_(mono|stereo)_avx2$' "$checkout/symbols" >"$checkout/variants"
    [[ $(wc -l <"$checkout/variants") == 8 ]]
    cat "$checkout/variants"
done
