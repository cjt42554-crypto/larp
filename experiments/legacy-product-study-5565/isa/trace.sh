#!/usr/bin/env bash
# Use the same input containers for separate untimed RADV diagnostics.
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd)"
script=$(realpath -e "$1")
out=$(realpath -e "$2")
tag=$3
a=$4
b=$5
export LEGACY_KIND=$6
unset LEGACY_TIMING
test -f "$out/base-larp-shader.exe"
test -f "$script"
test "$(grep -c '^unset .* RADV_DEBUG$' "$script")" = 1
temp=$(mktemp "$out/radv-XXXXXX")
trap 'rm -- "$temp"' EXIT
sed '/^unset .*RADV_DEBUG$/a export RADV_DEBUG=shaders' "$script" >"$temp"
bash "$temp" "$out" radeon "$a" "$b" "$tag"
log="$out/$tag-radeon-$a-$b/device.log"
grep -qx "Compute Shader" "$log"
grep -qx "disasm:" "$log"
gzip -2 -c "$log" >"$log.gz"
gzip -dc "$log.gz" | cmp "$log" -
rm -- "$log"
