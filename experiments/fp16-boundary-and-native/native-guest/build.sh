#!/usr/bin/env bash
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
variant="${1:?Expected baseline or marked}"
case "$variant" in baseline|marked) ;; *) exit 2 ;; esac
checkout="$here/$variant"
test -d "$checkout/crates/larp-shader"
python3 - "$checkout" "$here/guest_half.rs" <<'PY'
from pathlib import Path
import shutil
import sys

checkout, probe = map(Path, sys.argv[1:])
emit = checkout / "crates/larp-shader/src/emit"
module = emit / "buffer_tests/gpu"
module.mkdir(parents=True, exist_ok=True)
shutil.copyfile(probe, module / "guest_half.rs")
tests = emit / "buffer_tests.rs"
text = tests.read_text()
anchor = "mod gpu {\n"
assert text.count(anchor) == 1
if "    mod guest_half;\n" not in text:
    tests.write_text(text.replace(anchor, anchor + "    mod guest_half;\n", 1))
PY
target="${F16_CARGO_TARGET:-x86_64-pc-windows-gnu}"
cd "$checkout"
cargo test --locked --target "$target" --target-dir "$here/target-$variant" \
    -p larp-shader --lib --no-run --message-format=json >"$here/$variant-build.json" \
    2>"$here/$variant-build.log"
python3 - "$here" "$variant" <<'PY'
import json
from pathlib import Path
import sys

root = Path(sys.argv[1])
variant = sys.argv[2]
for line in (root / f"{variant}-build.json").read_text().splitlines():
    obj = json.loads(line)
    if obj.get("reason") == "compiler-artifact" and obj.get("executable"):
        if obj["target"]["name"] == "larp_shader" and obj["profile"]["test"]:
            (root / f"{variant}.path").write_text(obj["executable"] + "\n")
            print(obj["executable"])
            break
else:
    raise SystemExit("Could not locate the larp-shader test executable")
PY
