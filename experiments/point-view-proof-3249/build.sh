#!/usr/bin/env bash
# Start from the PR head. Only the disposable export receives the patches.
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
repo="$(realpath -e "${1:?local LARP repository}")"
out="$(realpath -m "${2:?new output directory}")"
mkdir "$out" "$out/code"
git -C "$repo" archive feee14507401eaed1a9aec36aacb9fc57df4a24f | tar -xf - -C "$out/code"
cd "$out/code"
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$out/target}" CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0
target=${POINT_TARGET:-x86_64-pc-windows-gnu}
apply_patch_file() {
    git apply --whitespace=error-all "$bundle/patches/$1.patch"
}
build_shader_tests() {
    local role=$1 exe
    cargo test --locked -p larp-shader --lib --target "$target" --no-run --message-format=json >"$out/$role.jsonl"
    exe="$(python3 -B - "$out/$role.jsonl" <<'PY'
import sys, json
with open(sys.argv[1]) as f:
    paths = [x["executable"] for x in map(json.loads, f)
             if x["reason"] == "compiler-artifact" and x["profile"]["test"]
             and x["target"]["name"] == "larp_shader" and x["executable"]]
if len(paths) != 1:
    raise ValueError("expected one shader test executable")
print(paths[0])
PY
)"
    cp "$exe" "$out/$role.exe"
}
apply_patch_file point-level
build_shader_tests original-lib
apply_patch_file no-fold
build_shader_tests fallback-lib
apply_patch_file texture
directory=crates/larp-shader/src/emit/buffer_tests/gpu
mkdir -p "$directory"
cp "$bundle/patches/point_views.rs" "$directory/"
build_shader_tests fallback
git apply -R --whitespace=error-all "$bundle/patches/no-fold.patch"
build_shader_tests original
(cd "$out" && sha256sum original-lib.exe fallback-lib.exe fallback.exe original.exe >build.sha256)
