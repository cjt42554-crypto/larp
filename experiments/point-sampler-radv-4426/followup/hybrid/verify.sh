#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
sha256sum -c SHA256SUMS
PYTHONDONTWRITEBYTECODE=1 python3 verify.py "$@"
python3 analyze.py Radeon=evidence/radeon.tsv NVIDIA=evidence/nvidia.tsv | diff -u evidence/summary.tsv -
