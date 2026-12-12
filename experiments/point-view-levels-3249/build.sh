#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "${LARP_REPO:?supply a local larpcity/larp Git clone}" && pwd)"
out="${POINT_WORK:-$bundle/out}"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
target="${POINT_TARGET:-x86_64-pc-windows-gnu}"
head=feee14507401eaed1a9aec36aacb9fc57df4a24f
tree=358bd7d06eec47a17f42f2164811200a82e0ec8b
work="$(mktemp -d "$out/inputs.XXXXXXXX")"
mkdir "$work/direct"
git -C "$repo" archive "$head" | tar -C "$work/direct" -xf -
python3 -B "$bundle/integrate.py" "$repo" "$work/first" | tee "$work/tree"
grep -Fxq "tree $tree" "$work/tree"
python3 -B "$bundle/level-prep.py" "$work/first"
python3 -B "$bundle/prepare-old.py" "$work/direct" "$work/first"
printf 'Generated source trees in %s\n' "$work"
export CARGO_INCREMENTAL=0 CARGO_PROFILE_TEST_DEBUG=0
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$out/target}"
for arm in direct first;do
    (
        cd "$work/$arm"
        cargo test --locked --lib -j "${POINT_BUILD_JOBS:-2}" --target "$target" \
            -p larp-shader --no-run --message-format=json
    ) >"$work/$arm-build.jsonl"
    exe="$(python3 - "$work/$arm-build.jsonl" <<'PY'
import json, sys
with open(sys.argv[1]) as reader:
    paths = [data["executable"] for data in map(json.loads, reader)
             if data["reason"] == "compiler-artifact" and data["target"]["name"] == "larp_shader"
             and data["profile"]["test"] and data["executable"]]
assert len(paths) == 1
print(paths[0])
PY
)"
    cp "$exe" "$out/$arm.exe"
done
(cd "$out";sha256sum direct.exe first.exe >build.sha256)
