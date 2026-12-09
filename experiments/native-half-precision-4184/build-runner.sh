#!/usr/bin/env bash
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="$(realpath "${1:?Larp clone path}")"
rev="${2:-aad75b9e7399280b8c1227e45706cc50b20812e0}"
target="${F16_CARGO_TARGET:-}"
if [[ -z "$target" ]]; then
    host="$(rustc -vV | sed -n 's/^host: //p')"
    case "$host" in
        *-windows-*) target="$host" ;;
        *) target=x86_64-pc-windows-gnu ;;
    esac
fi
build="$(mktemp -d "$here/repro-build.XXXXXXXX")"
checkout="$build/src"
mkdir "$checkout"
git -C "$repo" archive "$rev" | tar -xf - -C "$checkout"
source="$checkout/crates/larp-shader/src/emit/buffer_tests.rs"
python3 - "$source" <<'PY'
from pathlib import Path
import sys
p = Path(sys.argv[1])
source = p.read_text().rstrip()
head, tail = source.rsplit("\n}", 1)
assert not tail
p.write_text(head + '\n    include!("f16_native_readback.rs");\n}\n')
PY
cp "$here/f16_native_readback.rs" "$(dirname "$source")/f16_native_readback.rs"
if ! (
    cd "$checkout"
    cargo test --locked --target "$target" --target-dir "$build/target" \
        -p larp-shader --lib --no-run --message-format=json
) > "$build/build.json" 2> "$build/build.log"; then
    tail -n 40 "$build/build.log" >&2
    exit 1
fi
python3 - "$build/build.json" "$here/runner.path" <<'PY'
import json
from pathlib import Path
import sys
log, result = map(Path, sys.argv[1:])
for line in log.read_text().splitlines():
    obj = json.loads(line)
    if obj.get("reason") == "compiler-artifact" and obj.get("executable"):
        if obj["target"]["name"] == "larp_shader" and obj["profile"]["test"]:
            result.write_text(obj["executable"] + "\n")
            print(obj["executable"])
            break
else:
    raise SystemExit("Could not locate the larp-shader test executable")
PY
