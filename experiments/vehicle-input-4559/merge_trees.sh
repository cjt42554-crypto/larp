#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

audit="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="$audit/full-history"
base=be926498685e2067f992b5f5db2f07d06fc45ed2
phone=7edf846f2291a84acc5f3d3d822100bafa242160
wheel=0bb6fe609632ad462d5a6eadb4ea2e1eabbf1cf5
mkdir -p "$audit/meta"

for order in 3247-3173 3173-3247; do
    if [[ "$order" == '3247-3173' ]]; then
        first="$phone"
        second="$wheel"
    else
        first="$wheel"
        second="$phone"
    fi
    tree="$(git -C "$repo" merge-tree --write-tree "$base" "$first")"
    joint="$(git -C "$repo" -c user.name='Input audit' -c user.email='input-audit@example.invalid' \
        commit-tree "$tree" -p "$base" -p "$first" -m 'Ephemeral merge audit')"
    git -C "$repo" merge-tree --write-tree "$joint" "$second" > "$audit/meta/merge-$order.txt"
done
cmp "$audit/meta/merge-3247-3173.txt" "$audit/meta/merge-3173-3247.txt"
cat "$audit/meta/merge-3247-3173.txt"
