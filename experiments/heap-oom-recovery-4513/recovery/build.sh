#!/usr/bin/env bash
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
variant="${1:?Expected baseline or fixed}"
case "$variant" in baseline|fixed) ;; *) exit 2 ;; esac
target="${HEAP_CARGO_TARGET:-x86_64-pc-windows-gnu}"
cd "$here/src-$variant"
if ! cargo test --locked --target "$target" --target-dir "$here/target-$variant" \
    -p larp-gpu --lib --no-run --message-format=json >"$here/$variant-build.json" \
    2>"$here/$variant-build.log"; then
    tail -n 50 "$here/$variant-build.log" >&2
    exit 1
fi
python3 - "$here" "$variant" <<'PY'
import json
from pathlib import Path
import sys

root = Path(sys.argv[1])
variant = sys.argv[2]
for line in (root / f"{variant}-build.json").read_text().splitlines():
    obj = json.loads(line)
    if obj.get("reason") == "compiler-artifact" and obj.get("executable"):
        if obj["target"]["name"] == "larp_gpu" and obj["profile"]["test"]:
            (root / f"{variant}.path").write_text(obj["executable"] + "\n")
            print(obj["executable"])
            break
else:
    raise SystemExit("Could not locate the larp-gpu test executable")
PY
