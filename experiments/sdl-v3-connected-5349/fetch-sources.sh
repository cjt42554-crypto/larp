#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
base=5253e0d9898f222c5e3c325b6aac359e084ce7d5
head=596b57f742a9fedbb4d73c8509f622641192fd4f
path=crates/larp-hle/src/modules
mkdir -p src-base src-head
for role in base head; do
    if [[ "$role" == base ]]; then ref="$base"; else ref="$head"; fi
    gh api "repos/larpcity/larp/contents/$path/gameinput/sdl.rs?ref=$ref" --jq .content \
        | base64 -d > "src-$role/sdl.rs"
done
gh api "repos/larpcity/larp/contents/$path/gameinput.rs?ref=$base" --jq .content \
    | base64 -d > src-base/gameinput.rs
sha256sum -c evidence/source.sha256
