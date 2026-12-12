#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "${1:?local larp Git clone}" && pwd)"
mkdir -- "${2:?fresh output directory}"
out="$(realpath -e "$2")"
base=6bf24d1fb2da9621ddd9af4710727e5f2d2781ae
src=crates/larp-gpu/src/host/sendprep.rs
git -C "$repo" diff --exit-code 67b7e005e44c8b204a94263b6de42084613d6dc9 "$base" -- "$src" crates/larp-gpu/src/host.rs
for version in series stages complete; do
    mkdir "$out/$version"
    git -C "$repo" archive "$base" "$src" | tar -xf - -C "$out/$version"
done
patch_in() {
    git -C "$out/$1" apply --whitespace=error-all "$bundle/$2"
}
patch_in series early/planner-stop.patch
patch_in series follow-up.patch
patch_in stages early/planner-stop.patch
patch_in stages guard/add-batching-and-tests.patch
cp "$out/stages/$src" "$out/batched.rs"
patch_in stages guard/conditional-reads.patch
cp "$out/stages/$src" "$out/conditional.rs"
patch_in stages local-only.patch
patch_in complete combined.patch
cmp "$out/complete/$src" "$out/series/$src"
cmp "$out/complete/$src" "$out/stages/$src"
sha256sum "$out/complete/$src"
bash "$bundle/early/reproduce.sh" "$repo" "$out/early"
bash "$bundle/prefix/reproduce.sh" "$repo" "$out/prefix"
bash "$bundle/reads/reproduce.sh" "$repo" "$out/batched.rs" "$out/reads"
for table in boundaries mixed mixed-boundaries mutations; do
    cmp "$out/early/$table.tsv" "$bundle/early/reference/$table.tsv"
done
for version in prefix reads; do
    cmp "$out/$version/mutations.tsv" "$bundle/$version/reference/mutations.tsv"
    cmp "$out/$version/counts.tsv" "$bundle/$version/reference/counts.tsv"
done
bash "$bundle/local/reproduce.sh" "$repo" "$bundle/select" "$out/local"
for t in mutations counts summary; do
    cmp "$out/local/$t.tsv" "$bundle/local/reference/$t.tsv"
done
