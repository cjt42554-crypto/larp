#!/usr/bin/env bash
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="$(realpath "${1:?Larp clone}")"
variant="${2:?baseline or fixed}"
case "$variant" in baseline|fixed) ;; *) exit 2 ;; esac
revision="$(git -C "$repo" rev-parse '9e67deae^{commit}')"
expected=1e45a3b34b82e3680106d7c8bc2fc04803256fbbfe43442d1dfc4c6e2e292b9e
checkout="$here/src-$variant"
mkdir "$checkout"
git -C "$repo" archive "$revision" | tar -xf - -C "$checkout"
cd "$checkout"
frozen="$here/frozen.patch"
if [[ ! -f "$frozen" ]]; then
    frozen="$checkout/frozen.patch"
    base64 --decode "$here/frozen.patch.b64" > "$frozen"
fi
printf '%s  %s\n' "$expected" "$frozen" | sha256sum --check --status
if [[ "$variant" == fixed ]]; then
    git apply --check "$frozen"
    git apply "$frozen"
fi
package="crates/larp-shader/src"
cp "$here/compile_cost.rs" "$package/emit/compile_cost.rs"
printf '\n#[doc(hidden)]\npub mod compile_cost;\n' >> "$package/emit/mod.rs"
mkdir -p "$package/bin"
cat > "$package/bin/med3_compile_cost.rs" <<'RS'
fn main() {
    larp_shader::emit::compile_cost::run();
}
RS
cargo build --locked --release --target-dir "$here/target-$variant" \
    -p larp-shader --bin med3_compile_cost > "$here/$variant-build.log" 2>&1
printf '%s\n' "$revision" > "$here/$variant.revision"
