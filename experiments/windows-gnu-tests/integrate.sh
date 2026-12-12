#!/usr/bin/env bash
# Materialize the exact five-file integration without changing any checkout.
set -euo pipefail

if [[ $# != 2 ]]; then
    echo 'Usage: bash integrate.sh /path/to/larp NEW_SOURCE_DIRECTORY' >&2
    exit 2
fi
kit=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$1" && pwd)
dest=$2
base=75d6c439d1cd11e3d6c8bf1c65a15d0207298c8f
fix=d732de1885540596384e8f10ed0019e8e736c63c
merged=$(git -C "$repo" merge-tree --write-tree "$base" "$fix")
test "$merged" = 031653773c5d73ca5e07513db4c3306468bc8ae3
tmp=$(mktemp -d)
trap 'if [[ -f "$tmp/index" ]]; then unlink "$tmp/index"; fi; rmdir "$tmp"' EXIT
export GIT_INDEX_FILE="$tmp/index"
git -C "$repo" read-tree "$merged"
git -C "$repo" apply --cached --whitespace=error-all \
    "$kit/sampler/sampler-lock-test.patch" "$kit/quotient/test-only.patch"
tree=$(git -C "$repo" write-tree)
test "$tree" = e74bb15546db50fbe63bdf8c900148ada00f6194
git -C "$repo" diff --check "$base" "$tree"
mkdir -- "$dest"
git -C "$repo" archive "$tree" | tar -x -C "$dest"
printf 'Materialized tree %s\n' "$tree"
