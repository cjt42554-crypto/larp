#!/usr/bin/env bash
set -euo pipefail

bundle="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="$(realpath -e "${1:?supply a Larp clone with the pinned revision}")"
base=d5d83e63a85c62970a0ddea78c22e15b499e9d16
scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT

cd "$bundle"
sha256sum -c evidence/SHA256SUMS
git -C "$repo" archive "$base" | tar -xf - -C "$scratch"
git -C "$scratch" apply --unidiff-zero --check --whitespace=error-all "$bundle/cardzones-display.patch"
git -C "$scratch" apply --unidiff-zero --whitespace=error-all "$bundle/cardzones-display.patch"
(cd "$scratch" && sha256sum -c "$bundle/evidence/applied-files.sha256")
cp -R "$bundle/tools/queue-report/." "$scratch/tools/queue-report/"

cd "$scratch/tools/queue-report"
export PYTHONDONTWRITEBYTECODE=1
python3 -m unittest -v
python3 cardzones_ab.py compare fixtures/cardzones/baseline.log fixtures/cardzones/candidate.log \
  fixtures/cardzones/pairs.tsv > "$scratch/synthetic-ab.json"
python3 cardzones_ab.py windows "$bundle/evidence/normal-report.log" > "$scratch/report-entry.json"
python3 - "$scratch/report-entry.json" <<'PY'
import json
from pathlib import Path
import sys

first, second = json.loads(Path(sys.argv[1]).read_text())
assert (first["frames"], first["marks_not_taken"]) == (7, 3)
assert first["queues"]["graphics"]["clock_hz"] is None
assert first["queues"]["graphics"]["zones"]["f8425d3c03df62a0"]["ticks"] == 20
assert second["frames"] == second["marks_not_taken"] == 0
assert all(zone is None for queue in second["queues"].values() for zone in queue["zones"].values())
PY
