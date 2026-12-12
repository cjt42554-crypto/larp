#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
kit="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "${1:?repository}" && pwd)"
mkdir -p "$2"
out="$(cd "$2" && pwd)"
pin=145c11692b41ed418526c09f40c88cd2551d57ca
mkdir -p "$out"/{original,source,bin,fixtures}
git -C "$repo" archive "$pin" Cargo.toml crates/larp-formats tools/audio-tests crates/larp-hle/src/modules/audio.rs |tar -C "$out/original" -xf -
python3 -B "$kit/split-source.py" "$repo" "$out/source"
python3 -B - "$out" "$kit" <<'PY'
from pathlib import Path
import re, sys
out, kit = map(Path, sys.argv[1:])
manifest = out / "original/Cargo.toml"
text, count = re.subn(r"(?m)^members = \[.*\]$", 'members = ["crates/larp-formats"]', manifest.read_text(), count=1)
assert count == 1
manifest.write_text(text)
for f in ("active-mono", "stereo-midpoint", "stereo-frame-valid", "stereo-inverted-valid"):
    data=bytes.fromhex((kit/(f+".hex")).read_text())
    assert (len(data),int.from_bytes(data[:2],"big")>>1)==((1228,9818) if f=="active-mono" else (69,546))
    (out/"fixtures"/(f+".bin")).write_bytes(data)
PY
export CARGO_TARGET_DIR="$out/target" CARGO_PROFILE_RELEASE_DEBUG=0 CARGO_INCREMENTAL=0
export RUSTFLAGS='-Ctarget-cpu=x86-64'
python3 -B "$kit/make-arms.py" "$out/source"
for arm in 145c1169 f21a0d60 4649-preserve-pcm count-halves parallel-sign;do
    checkout="$out/$arm"
    test ! -d "$checkout"
    cp -a "$out/original" "$checkout"
    cp "$out/source/$arm.rs" "$checkout/crates/larp-formats/src/xma.rs"
    modules="$checkout/crates/larp-hle/src/modules"
    cp "$kit/voicebench.rs" "$modules/voicebench.rs"
    printf '\n#[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]\n#[path = "voicebench.rs"]\nmod voicebench;\n' >>"$modules/audio.rs"
    manifest="$checkout/tools/audio-tests/Cargo.toml"
    if ! cargo test --locked --release -j 2 --manifest-path "$manifest" --no-run --message-format=json >"$checkout/build.jsonl" 2>"$checkout/build.log";then
       tail -9 "$checkout/build.log"
       jq -r 'select(.reason=="compiler-message" and .message.level=="error")|.message.rendered' "$checkout/build.jsonl"|head -42
       exit 1
    fi
    executable="$(jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_audio_tests" and .profile.test)|.executable' "$checkout/build.jsonl")"
    cp "$executable" "$out/bin/$arm"
    (cd "$out/bin"; sha256sum "$arm")
done
