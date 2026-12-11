#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
sha256sum -c evidence/SHA256SUMS
python3 analyze.py Radeon=evidence/radeon.tsv NVIDIA=evidence/nvidia.tsv \
    NVIDIA-first=evidence/nvidia-first.tsv | diff -u evidence/summary.tsv -
