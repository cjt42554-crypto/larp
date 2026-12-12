#!/usr/bin/env bash
set -euo pipefail

bundle="$(cd -- "$(dirname -- "$0")" && pwd)"
repo="$(cd -- "${1:?local Larp checkout}" && pwd)"
fixture="$(realpath -- "${2:?authored hex fixture}")"
out="${3:?output folder}"
mkdir -p -- "$out"
out="$(realpath -- "$out")"
export CARGO_TARGET_DIR="$out/target"
export CARGO_NET_OFFLINE=true CARGO_INCREMENTAL=0
export CARGO_PROFILE_RELEASE_DEBUG=0
export RUSTFLAGS="${XMA_RUSTFLAGS:--Ctarget-cpu=x86-64 -Clink-arg=-static}"

for arm in "${@:4}"; do
    checkout="$out/source-$arm"
    mkdir -- "$checkout"
    git -C "$repo" archive 145c11692b41ed418526c09f40c88cd2551d57ca \
        Cargo.toml crates/larp-formats tools/audio-tests crates/larp-hle/src/modules/audio.rs \
        | tar -x -C "$checkout"
    python3 -B - "$checkout" <<'PY'
from pathlib import Path
import sys

base = Path(sys.argv[1])
# The standalone audio harness otherwise refuses Windows because main normally
# has larp-hle on that target. Its production HLE module is also usable with
# the same Win32 APIs linked here. The rest of the native shim stays intact.
harness = base / "tools/audio-tests"
shim = harness / "src/lib.rs"
contents = shim.read_text()
guard = '#[cfg(windows)]\ncompile_error!("On Windows, run cargo test -p larp-hle modules::audio instead");\n\n'
assert contents.count(guard) == 1
shim.write_text(contents.replace(guard, ""))
manifest = harness / "Cargo.toml"
manifest.write_text(manifest.read_text() + """
[target.'cfg(windows)'.dependencies]
windows-sys = { version = "=0.61.2", features = [
    "Win32_Foundation",
    "Win32_System_Memory",
    "Win32_System_Threading",
] }
""")
# This archive includes just the dependency-free formats crate. Keep the
# original inherited workspace fields and avoid resolving unrelated members.
root = base / "Cargo.toml"
import re
t = root.read_text()
t, count = re.subn(r"(?m)^members = \[.*\]$", 'members = ["crates/larp-formats"]', t, count=1)
assert count == 1
root.write_text(t)
PY
    python3 -B "$bundle/prepare-worker.py" "$checkout" "$bundle/source/$arm.rs" "$fixture"
    manifest="$checkout/tools/audio-tests/Cargo.toml"
    cargo +1.100.1 test --offline --release -j 1 --target x86_64-pc-windows-gnu \
        --manifest-path "$manifest" --no-run --message-format=json \
        > "$checkout/cargo.jsonl" 2> "$checkout/build.log" || { tail -18 "$checkout/build.log"; exit 1; }
    exe="$(jq -er 'select(.reason == "compiler-artifact" and .target.name == "larp_audio_tests" and .profile.test) | .executable' "$checkout/cargo.jsonl")"
    cp -- "$exe" "$out/$arm.exe"
    (cd "$out"; sha256sum "$arm.exe")
done
