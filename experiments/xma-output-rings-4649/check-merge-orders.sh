#!/usr/bin/env bash
set -euo pipefail

repo="$(cd -- "${1:?local larpcity/larp repository}" && pwd)"
dest="${2:?new directory for merge diagnostics}"
mkdir -- "$dest"
dest="$(realpath -e "$dest")"
objects="$(git -C "$repo" rev-parse --path-format=absolute --git-path objects)"
scratch="$dest/scratch"
git init --quiet "$scratch"
printf '%s\n' "$(realpath -e "$objects")" > "$scratch/.git/objects/info/alternates"
export GIT_CONFIG_COUNT=2
export GIT_CONFIG_KEY_0=user.name GIT_CONFIG_VALUE_0=Replay
export GIT_CONFIG_KEY_1=user.email GIT_CONFIG_VALUE_1=replay@example.invalid
export GIT_AUTHOR_DATE=2026-12-11T00:00:00Z GIT_COMMITTER_DATE=2026-12-11T00:00:00Z
main=145c11692b41ed418526c09f40c88cd2551d57ca
xma=06e452d9de222c1e224c3f56ea218608aed0d3d6
dsp=f21a0d60205695cc03ee99715e7e8bba13082cec
convolution=crates/larp-hle/src/modules/dsp/convolution.rs
fft=crates/larp-hle/src/modules/dsp/fft.rs
xma_source=crates/larp-formats/src/xma.rs

merge_attempt() {
    local tag="$1" left="$2" right="$3" status=0
    git -C "$scratch" -c merge.conflictStyle=zdiff3 merge-tree --write-tree --name-only "$left" "$right" \
        > "$dest/$tag.txt" || status=$?
    if (( status > 1 )); then
        cat "$dest/$tag.txt" >&2
        return "$status"
    fi
    local tree
    read -r tree < "$dest/$tag.txt"
    printf '%s\t%s\t%s\t' "$tag" "$status" "$tree"
    awk 'NR > 1 { if (NF == 0) exit; if (n++) printf ","; printf "%s", $0 } END { if (!n) printf "-"; printf "\n" }' "$dest/$tag.txt"
}

printf 'attempt\tgit_status\ttree\tconflicts\n'
merge_attempt main-first-xma "$main" "$xma"
merge_attempt main-first-combined "$main" "$dsp"

read -r first_tree < "$dest/main-first-xma.txt"
first_merge="$(git -C "$scratch" commit-tree "$first_tree" -p "$main" -p "$xma" -m 'Local replay of XMA-first order')"
merge_attempt xma-first-then-combined "$first_merge" "$dsp"

# Explore the opposite sequence with the unambiguous resolution of the DSP
# conflict: retain both current-main DSP files. Inspect the new branch only
# as an XMA optimization. The exact conflict remains in the receipt above.
read -r second_tree < "$dest/main-first-combined.txt"
git -C "$scratch" read-tree "$second_tree"
for file in "$convolution" "$fft"; do
    blob="$(git -C "$scratch" rev-parse "$main:$file")"
    git -C "$scratch" update-index --cacheinfo "100644,$blob,$file"
done
restored="$(git -C "$scratch" write-tree)"
[[ "$(git -C "$scratch" diff --name-only "$main" "$restored")" == "$xma_source" ]]
git -C "$scratch" show "$restored:$xma_source" | sed -n '/pub fn resume(&mut self/,/return false/p' | rg -q 'carry.samples.iter\(\).any'
second_merge="$(git -C "$scratch" commit-tree "$restored" -p "$main" -p "$dsp" -m 'Local XMA-only resolution of DSP conflict')"
merge_attempt combined-first-then-xma "$second_merge" "$xma"
merge_attempt raw-heads-xma-first "$xma" "$dsp"
merge_attempt raw-heads-combined-first "$dsp" "$xma"
