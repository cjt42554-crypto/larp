#!/usr/bin/env bash
set -euo pipefail

if (( $# != 2 )); then
    printf 'Usage: %s LARP_GIT_REPOSITORY OUTPUT_DIRECTORY\n' "$0" >&2
    exit 2
fi

bundle=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$(cd -- "$1" && pwd)
base=11391f3a8f03424e47f8746638732ddbe7ab50c2
git -C "$repo" cat-file -e "$base^{commit}"
mkdir -p -- "$2"
output=$(cd -- "$2" && pwd)
checkout=$(mktemp -d "$output/source.XXXXXXXX")
git -C "$repo" archive "$base" | tar -x -C "$checkout"

git -C "$checkout" apply --check --whitespace=error "$bundle/fdiv-opcode-fix.patch"
git -C "$checkout" apply --whitespace=error "$bundle/fdiv-opcode-fix.patch"
printf '%s\n' "$checkout"
