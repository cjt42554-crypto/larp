#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

kit="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo=""
if [[ $# -gt 0 ]]; then repo="$(realpath -e -- "$1")"; fi
cd -- "$kit"
sha256sum --strict -c SHA256SUMS
python3 -B fixture/verify-readbacks.py
if [[ -z "$repo" ]]; then exit 0; fi

revision=d5d83e63a85c62970a0ddea78c22e15b499e9d16
test "$(git -C "$repo" rev-parse "$revision^{tree}")" = 63f9a6ec6ddc537864863e02a1d99b68a91a9701
git -C "$repo" -c tar.umask=0002 archive --format=tar "$revision" |
    sha256sum -c evidence/base-archive.sha256

python3 - "$kit" "$repo" <<'PY'
from pathlib import Path
from shutil import copytree
from subprocess import run
from tempfile import TemporaryDirectory
import sys

kit, repo = map(Path, sys.argv[1:])
with TemporaryDirectory(prefix="larp-fp16-arms-") as tmp:
    root = Path(tmp)
    for role in ("full", "boundary"):
        run(["bash", str(kit / "prepare-arm.sh"), str(repo), role, str(root / role)], check=True)
    tools = root / "full/tools"
    queue_report = tools / "queue-report"
    copytree(kit / "tools/queue-report", queue_report, dirs_exist_ok=True)
    for parser in (tools / "frame-report", queue_report):
        run([sys.executable, "-B", "-m", "unittest"], cwd=parser, check=True)
PY
