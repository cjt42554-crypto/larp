#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

lab="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source="${F32_COST_SOURCE:-$(dirname -- "$lab")/larp}"
base=aad75b9e7399280b8c1227e45706cc50b20812e0
variant="${1:?usage: build.sh base|candidate [run-label]}"
label="${2:-$variant}"
[[ "$label" =~ ^[a-z0-9-]+$ ]]
revision="$base"
use_patch=false
case "$variant" in
    base) snapshot="$base" ;;
    candidate)
        if [[ -n "${F32_COST_CANDIDATE_SHA:-}" ]]; then
            revision="$F32_COST_CANDIDATE_SHA"
            [[ "$revision" =~ ^[0-9a-f]{40}$ ]]
            test "$(git -C "$source" rev-parse "$revision^")" = "$base"
            snapshot="$revision"
        else
            use_patch=true
            snapshot="$(sha256sum "$lab/snapshot.patch" | cut -d' ' -f1)"
        fi
        ;;
    *) printf 'Unknown source variant: %s\n' "$variant" >&2; exit 1 ;;
esac

run="$lab/runs/$label"
checkout="$run/checkout"
if [[ ! -d "$checkout" ]]; then
    mkdir -p "$checkout"
    git -C "$source" archive "$revision" | tar -xf - -C "$checkout"
    if $use_patch; then
        git -C "$checkout" apply "$lab/snapshot.patch"
    fi
    printf '%s\n' "$snapshot" > "$run/source-id"
fi
test "$(cat "$run/source-id")" = "$snapshot"
install -m 644 "$lab/f32_cost.rs" "$checkout/crates/larp-shader/src/emit/f32_cost.rs"
if ! rg -q '^pub mod f32_cost;$' "$checkout/crates/larp-shader/src/emit/mod.rs"; then
    printf '\n#[doc(hidden)]\npub mod f32_cost;\n' >> "$checkout/crates/larp-shader/src/emit/mod.rs"
fi
mkdir -p "$checkout/crates/larp-shader/src/bin"
cat > "$checkout/crates/larp-shader/src/bin/f32_cost.rs" <<'EOF'
fn main() {
    larp_shader::emit::f32_cost::run();
}
EOF

export PATH="${F32_COST_RUSTUP_BIN:-$HOME/.cargo/bin}:$PATH"
export CARGO_TARGET_DIR="$run/target"
cd "$checkout"
cargo +1.99.1 build --release --locked -j "${F32_COST_JOBS:-2}" -p larp-shader --bin f32_cost 2>&1 | tee "$run/build.log"
