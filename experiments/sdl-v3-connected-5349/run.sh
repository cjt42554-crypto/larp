#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
mode="${1:-programmable}"
case "$mode" in programmable|virtual|timing) ;; *) exit 2 ;; esac
rust=("${SDL_TEST_RUSTC:-rustc}")
if [[ -n "${SDL_TEST_RUST_TOOLCHAIN:-}" ]]; then rust+=("+$SDL_TEST_RUST_TOOLCHAIN"); fi
python3 prepare.py

extra=()
if [[ "$mode" != programmable ]]; then
    headers="${SDL_TEST_HEADERS:?supply the directory that contains SDL3/SDL.h}"
    "${SDL_TEST_CC:-cc}" -std=c17 -Wall -Wextra -Werror -I "$headers" -c virtual_driver.c -o virtual_driver.o
    extra=(--cfg real_sdl -C link-arg=virtual_driver.o -C 'link-arg=-Wl,-l:libSDL3.so.0' -C link-arg=-ldl)
fi
if [[ "$mode" == timing ]]; then extra+=(--cfg cpu_bench -O); fi

for role in base head; do
    flags=()
    if [[ "$role" == head ]]; then flags+=(--cfg after); fi
    output="probe-$mode-$role"
    "${rust[@]}" --edition 2024 --test "${extra[@]}" "${flags[@]}" fixture.rs -o "$output"
    if [[ "$mode" == virtual ]]; then
        bash isolate.sh "$output" 'sdl::virtual_sdl' --test-threads=1 --nocapture \
            | tee "$mode-$role.log"
        grep -Fq 'test result: ok. 3 passed; 0 failed;' "$mode-$role.log"
        grep -Fq 'SDL 3.4.2' "$mode-$role.log"
    elif [[ "$mode" == programmable ]]; then
        "./$output" 'sdl::lifecycle' --test-threads=1 --nocapture | tee "$mode-$role.log"
        grep -Fq 'test result: ok. 8 passed; 0 failed;' "$mode-$role.log"
    fi
done
if [[ "$mode" == timing ]]; then python3 benchmark.py capture; fi
