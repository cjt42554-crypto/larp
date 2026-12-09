#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" != Linux || $# -ne 1 ]]; then
    printf 'Usage on Linux: bash reproduce-cpu.sh NEW_RESULTS_DIRECTORY\n' >&2
    exit 2
fi
for program in cargo rustc python3 dxc dxv; do
    command -v "$program" >/dev/null || { printf 'Missing %s on PATH\n' "$program" >&2; exit 2; }
done

package=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
results=$(realpath -m -- "$1")
if [[ -e "$results" ]]; then
    printf 'Results path already exists: %s\n' "$results" >&2
    exit 2
fi
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
source_dir="$scratch/source"
mkdir "$source_dir"

base=1243a7b09f00129114726d15fea8db49b944b666
head=cc98dd3e20e52b4d59e089b989d2a3f217254a03
fetch() {
    curl --fail --silent --show-error --location --retry 2 --max-time 90 \
        --proto '=https' --proto-redir '=https' --output "$2" "$1"
}

if [[ -n "${LARP_SOURCE:-}" ]]; then
    git -C "$LARP_SOURCE" archive "$base" | tar -xf - -C "$source_dir"
else
    fetch "https://codeload.github.com/larpcity/larp/tar.gz/$base" "$scratch/base.tar.gz"
    tar -xf "$scratch/base.tar.gz" --strip-components=1 -C "$source_dir"
fi
emit=crates/larp-shader/src/emit
raw="https://raw.githubusercontent.com/larpcity/larp/$head/$emit"
fetch "$raw/bitcode/opt.rs" "$source_dir/$emit/bitcode/opt.rs"
fetch "$raw/mod.rs" "$source_dir/$emit/mod.rs"

cd -- "$source_dir"
sha256sum --check "$package/source-sha256.txt"
cp -- "$package/"hoist_{audit,native}.rs "$emit/"
printf '\n#[doc(hidden)]\npub mod hoist_audit;\n#[doc(hidden)]\npub mod hoist_native;\n' >> "$emit/mod.rs"
bin=crates/larp-shader/src/bin
mkdir -p "$bin"
printf 'fn main() { larp_shader::emit::hoist_audit::capture(); }\n' > "$bin/hoist-audit.rs"
printf 'fn main() { larp_shader::emit::hoist_native::capture(); }\n' > "$bin/hoist-native.rs"

export CARGO_TARGET_DIR="$scratch/target"
cargo build --release --locked -p larp-shader --bin hoist-audit --bin hoist-native
mkdir -p "$results"
python3 "$package/run_cpu.py" "$CARGO_TARGET_DIR/release" "$results"
