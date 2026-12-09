#!/usr/bin/env bash
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="$(realpath "${1:?Larp clone}")"
variant="${2:?expected base, frozen or committed}"
baseline=9e67deae61b30935407fdf248085f8a98af71c78
case "$variant" in
    base)
        revision="$baseline"
        lower=adcc8afd88cc5813fa75943157a74d32c8f61b280930b87708d141f616d25925
        ;;
    frozen)
        revision="$baseline"
        lower=bb585c62ed7d1a9f92b900120115dd5be7abd5c1fea8985a70a5e19fa3377875
        ;;
    committed)
        revision=fa1f26aed04d583bda40569ad671839b5c8ba22e
        lower=06aec56ef84368cbcadda861661c587631e7173c9aace2cfba55040594c49a0b
        ;;
    *) exit 2 ;;
esac
source="$here/src-$variant"
out="$here/$variant"
mkdir "$source" "$out"
git -C "$repo" archive "$revision" | tar -xf - -C "$source"
if [[ "$variant" == frozen ]]; then
    patch="$out/decoded.patch"
    base64 --decode "$here/../physical/with-omod.patch.b64" > "$patch"
    printf '%s  %s\n' 1e45a3b34b82e3680106d7c8bc2fc04803256fbbfe43442d1dfc4c6e2e292b9e "$patch" | sha256sum -c -
    git -C "$source" apply --check "$patch"
    git -C "$source" apply "$patch"
fi
cd "$source"
printf '%s  %s\n' "$lower" crates/larp-shader/src/emit/lower.rs | sha256sum -c -
printf '%s\n' "$revision" > "$out/revision"
fixture=crates/larp-shader/src/emit/buffer_tests/gpu
mkdir -p "$fixture"
cp "$here/med3_timing.rs" "$fixture/"
python3 - <<'PY'
from pathlib import Path
p = Path("crates/larp-shader/src/emit/buffer_tests.rs")
text = p.read_text()
anchor = "mod gpu {"
assert text.count(anchor) == 1
p.write_text(text.replace(anchor, anchor + "\n    mod med3_timing;", 1))
PY
cargo test --locked --target x86_64-pc-windows-gnu --target-dir "$here/target-$variant" \
    -p larp-shader --lib --no-run --message-format=json > "$out/build.jsonl" \
    2>"$out/build.log"
python3 - "$out" <<'PY'
import json
from pathlib import Path
import sys

out = Path(sys.argv[1])
events = (json.loads(line) for line in (out / "build.jsonl").read_text().splitlines())
[exe] = [e["executable"] for e in events if e.get("reason") == "compiler-artifact"
         and e.get("executable") and e["target"]["name"] == "larp_shader" and e["profile"]["test"]]
(out / "exe.path").write_text(exe + "\n")
print(exe)
PY
