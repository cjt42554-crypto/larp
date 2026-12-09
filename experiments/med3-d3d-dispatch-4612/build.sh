#!/usr/bin/env bash
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="$(realpath "${1:?Larp clone}")"
role="${2:?base or d2}"
out="$(realpath -m -- "${3:?new build directory}")"
case "$role" in
    base) revision=9e67deae61b30935407fdf248085f8a98af71c78 ;;
    d2) revision=d2a832c2823b5bc3e89e78c1a4511b95309e3ef5 ;;
    *) exit 2 ;;
esac
[[ "$(git -C "$repo" rev-parse --verify "$revision^{commit}")" == "$revision" ]]
mkdir "$out"
mkdir "$out/source"
git -C "$repo" archive "$revision" | tar -xf - -C "$out/source"
printf '%s\n' "$revision" > "$out/revision"
python3 -B "$here/prepare.py" "$out/source"
cd "$out/source"
cargo test --locked --target x86_64-pc-windows-gnu --target-dir "$out/target" \
    -p larp-shader --lib --no-run --message-format=json > "$out/build.jsonl" 2>"$out/build.log"
python3 -B - "$out" <<'PY'
import json
from pathlib import Path
import sys

out = Path(sys.argv[1])
events = (json.loads(line) for line in (out / "build.jsonl").read_text().splitlines())
[exe] = [event["executable"] for event in events if event.get("reason") == "compiler-artifact"
         and event.get("executable") and event["target"]["name"] == "larp_shader" and event["profile"]["test"]]
(out / "exe.path").write_text(exe + "\n")
PY
