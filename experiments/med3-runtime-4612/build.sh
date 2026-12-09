#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="$(realpath "${1:?pass a Larp Git checkout containing d2a832c}")"
out="$(realpath -m "${2:?pass a path for new output}")"
revision=d2a832c2823b5bc3e89e78c1a4511b95309e3ef5
variant="${3:-candidate}"
case "$variant" in candidate|baseline) ;; *) exit 2 ;; esac
mkdir "$out"
mkdir "$out/source"
git -C "$repo" archive "$revision" | tar -xf - -C "$out/source"
if [[ "$variant" == candidate ]]; then
    base64 --decode "$here/candidate.patch.b64" > "$out/candidate.patch"
    printf '%s  %s\n' f1b28bd9ba38fc9c5297191bca6068dfd190524dec96742dfa493f8de122f914 "$out/candidate.patch" | sha256sum --check --status
    git -C "$out/source" apply --check "$out/candidate.patch"
    git -C "$out/source" apply "$out/candidate.patch"
fi
python3 -B "$here/fixtures/prepare.py" "$out/source"
cd "$out/source"
CARGO_PROFILE_TEST_DEBUG=0 cargo +1.99.1 test --locked --target x86_64-pc-windows-gnu \
    --target-dir "$out/target" -p larp-shader --lib --no-run --message-format=json \
    > "$out/build.jsonl" 2> "$out/build.log"
python3 - "$out" <<'PY'
import json
from pathlib import Path
import sys
out = Path(sys.argv[1])
artifacts = (json.loads(row) for row in (out / 'build.jsonl').read_text().splitlines())
[exe] = [row['executable'] for row in artifacts if row.get('executable')
         and row['target']['name'] == 'larp_shader' and row['profile']['test']]
(out / 'exe.path').write_text(exe + '\n')
PY
