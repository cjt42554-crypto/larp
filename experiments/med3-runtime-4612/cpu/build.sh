#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="$(realpath "${1:?pass a Larp Git checkout containing d2a832c}")"
variant="${2:?choose baseline or fixed}"
case "$variant" in baseline|fixed) ;; *) exit 2 ;; esac
checkout="$here/src-$variant"
target="$here/target-$variant"
revision=d2a832c2823b5bc3e89e78c1a4511b95309e3ef5
mkdir "$checkout"
git -C "$repo" archive "$revision" | tar -xf - -C "$checkout"
cd "$checkout"
if [[ "$variant" == fixed ]]; then
    base64 --decode "$here/../candidate.patch.b64" > candidate.patch
    git apply --check candidate.patch
    git apply candidate.patch
fi
package=crates/larp-shader/src
cp "$here/compile_cost.rs" "$package/emit/compile_cost.rs"
printf '\n#[doc(hidden)]\npub mod compile_cost;\n' >> "$package/emit/mod.rs"
mkdir -p "$package/bin"
cat > "$package/bin/med3_compile_cost.rs" <<'RS'
fn main() {
    larp_shader::emit::compile_cost::run();
}
RS
cargo +1.99.1 build --locked --release --target-dir "$target" -p larp-shader --bin med3_compile_cost
deps="$target/release/deps"
rlib="$(find "$deps" -maxdepth 1 -name 'liblarp_shader-*.rlib' -print -quit)"
mkdir -p "$here/graphics/target-$variant/release"
rustc +1.99.1 --edition=2024 -O "$here/graphics/measure_graphics.rs" -L dependency="$deps" \
    --extern "larp_shader=$rlib" -o "$here/graphics/target-$variant/release/med3_compile_cost"
rustc +1.99.1 --edition=2024 -O "$here/../fixtures/graphics/probe.rs" -L dependency="$deps" \
    --extern "larp_shader=$rlib" -o "$here/graphics/target-$variant/release/probe"
