#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

kit="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="$(realpath -e -- "${1:?path to Larp Git clone}")"
arm="${2:?select full or boundary}"
destination="$(realpath -m -- "${3:?new source directory}")"
case "$arm" in
    full) expected=f598bb5791b753a8cd94b789c66cf44560103c04 ;;
    boundary) expected=e545a199fb64c3760263a09eaab94f9fedfabe5e ;;
    *) exit 2 ;;
esac

revision=d5d83e63a85c62970a0ddea78c22e15b499e9d16
lower=crates/larp-shader/src/emit/lower.rs
mkdir -- "$destination"
git -C "$repo" archive "$revision" | tar -xf - -C "$destination"
cd -- "$destination"
export GIT_CEILING_DIRECTORIES="$(dirname -- "$destination")"
test "$(git hash-object "$lower")" = 57bfaa88454ef1a68a537d6e4ae13d42f02be193
for patch in "$kit/twosum-$arm.patch" "$kit/cardzones-display.patch"; do
    git apply --check --unidiff-zero --whitespace=error-all "$patch"
    git apply --unidiff-zero --whitespace=error-all "$patch"
done
test "$(git hash-object "$lower")" = "$expected"
sha256sum -c "$kit/evidence/cardzones-files.sha256"
printf '%s %s %s\n' "$arm" "$revision" "$expected"
