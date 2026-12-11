#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
sha256sum -c SHA256SUMS
PYTHONDONTWRITEBYTECODE=1 python3 verify_evidence.py
temp="$(mktemp -d)"
trap 'rm -rf -- "$temp"' EXIT
"${CXX:-c++}" -O2 -std=c++20 -Wall -Wextra -Werror verify_numeric.cpp -o "$temp/oracle"
"$temp/oracle" | diff -u evidence/numeric.txt -
"$temp/oracle" --fixture | diff -u rtz_extra_cases.rs -
