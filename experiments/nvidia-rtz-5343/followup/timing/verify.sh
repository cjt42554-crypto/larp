#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
sha256sum -c data/SHA256SUMS
python3 verify.py
python3 analyze.py nvidia-corrected=data/nvidia-corrected.tsv \
    nvidia-scaled=data/nvidia-scaled.tsv radeon-scaled=data/radeon-scaled.tsv | diff -u data/summary.tsv -
