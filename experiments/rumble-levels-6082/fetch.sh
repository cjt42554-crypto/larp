#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
main=e59310e272f0701ca7c26a5eef8dfa144844bf9e
release=01a5913403c77f5f86823079791e963f92998daf
sdl=4efb4a0d95e8187a77f2574d197e6843e483c5bf
modules=crates/larp-hle/src/modules
for role in main release; do
    if [[ "$role" == main ]]; then
        ref="$main"
    else
        ref="$release"
    fi
    gh api -H 'Accept: application/vnd.github.raw+json' \
        "repos/larpcity/larp/contents/$modules/gameinput.rs?ref=$ref" > "$role-gameinput.rs"
    gh api -H 'Accept: application/vnd.github.raw+json' \
        "repos/larpcity/larp/contents/$modules/gameinput/playstation.rs?ref=$ref" > "$role-playstation.rs"
done
gh api -H 'Accept: application/vnd.github.raw+json' \
    "repos/libsdl-org/SDL/contents/src/joystick/hidapi/SDL_hidapi_ps5.c?ref=$sdl" > sdl-hidapi-ps5.c
