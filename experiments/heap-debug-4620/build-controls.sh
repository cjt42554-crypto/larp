#!/usr/bin/env bash
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="$(realpath -- "${1:?Git checkout containing both Larp revisions}")"
lab="$(realpath -m -- "${2:?Scratch output directory}")"
prepare="$here/native/.github/verification/heap-debug-4620/prepare.py"
target=x86_64-pc-windows-gnu
baseline=fa29b64edab86746ee7b1dbbb99984b42e517077
fixed=bcfdd6225f319fea79d94911047900a781e06d39

mkdir -p "$lab/fixture-bin"
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-3}"
export CARGO_PROFILE_TEST_DEBUG=0
for variant in baseline fixed; do
    if [[ "$variant" == baseline ]]; then rev="$baseline"; else rev="$fixed"; fi
    source="$lab/src-$variant"
    python3 "$prepare" "$repo" "$source" --revision "$rev"
    cd "$source"
    if ! cargo +1.99.1 test --locked --target "$target" --target-dir "$lab/target" -p larp-gpu \
        --lib --no-run --message-format=json >"$lab/$variant-build.json" 2>"$lab/$variant-build.log"; then
        tail -n 40 "$lab/$variant-build.log" >&2
        exit 1
    fi
    python3 - "$lab" "$variant" <<'PY'
import json
from pathlib import Path
import shutil
import sys

lab, variant = Path(sys.argv[1]), sys.argv[2]
for line in (lab / f"{variant}-build.json").read_text().splitlines():
    artifact = json.loads(line)
    if (
        artifact.get("reason") == "compiler-artifact"
        and artifact["target"]["name"] == "larp_gpu"
        and artifact["profile"]["test"]
        and artifact.get("executable")
    ):
        executable = lab / "fixture-bin" / f"{variant}.exe"
        shutil.copyfile(artifact["executable"], executable)
        (lab / f"{variant}.path").write_text(f"{executable}\n")
        print(executable)
        break
else:
    raise SystemExit("Could not locate the larp-gpu test executable")
PY
done
