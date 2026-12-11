#!/usr/bin/env bash
set -euo pipefail
study="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
app="$(jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp" and .executable!=null)|.executable' "$study/build-app-diagnostics.jsonl")"
test -f "$app"
out="$study/results/application"
mkdir -p "$out"
export WINEPREFIX="${FP16_TEST_PREFIX:-$study/../heap/prefix}"
export WINEDEBUG=-all WINEDLLOVERRIDES='mscoree=d;mshtml=d'
export LARP_SHADER_REPLACE=0 LARP_LOG=info
export LARP_FP16_WAVE_CAPTURE=1
unset DISPLAY WAYLAND_DISPLAY LARP_GAME_DIR LARP_SHADER_SAVE
wine="${FP16_TEST_WINE:-$HOME/.local/share/gta6-test/GE-Proton11-16-x86_64/files/bin/wine}"
cd "$study/authored-fixtures"
timeout 35s "$wine" "$app" --help > "$out/help.txt" 2>&1
timeout 35s "$wine" "$app" run --help > "$out/run-help.txt" 2>&1
timeout 35s "$wine" "$app" translate --list --jobs 1 . > "$out/translate.txt" 2>&1
sha256sum "$app" | awk '{print $1}' > "$out/application.sha256"
rg 'Usage:|^  translate|^  run' "$out/help.txt" "$out/run-help.txt"
cat "$out/translate.txt"
