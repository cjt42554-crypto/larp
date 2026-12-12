#!/usr/bin/env bash
set -euo pipefail

binary="$(realpath -e "${1:?supply a virtual SDL test executable}")"
shift
bench=()
if [[ -v SDL_BENCH_PADS ]]; then bench+=(--setenv SDL_BENCH_PADS "$SDL_BENCH_PADS"); fi
if [[ -v SDL_BENCH_TICKS ]]; then bench+=(--setenv SDL_BENCH_TICKS "$SDL_BENCH_TICKS"); fi
exec bwrap --unshare-all --die-with-parent --clearenv "${bench[@]}" \
    --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
    --dev /dev --proc /proc --tmpfs /run --tmpfs /tmp \
    --ro-bind "$binary" /probe /probe "$@"
