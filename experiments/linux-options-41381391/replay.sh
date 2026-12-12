#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "${1:?local larp repository}" && pwd)"
mkdir -- "${2:?new output directory}"
out="$(realpath -e -- "$2")"
pin=413813911a947c0f4b7dd32088111079538eb5ee
git -C "$repo" archive "$pin" linux | tar -x -C "$out"
for script in "$out"/linux/*.sh "$out"/linux/tests/*.sh; do
  if grep -q $'\r' "$script"; then
    echo "Unexpected CR byte in $script" >&2
    exit 1
  fi
done
bash "$bundle/run-isolated-linux-tests.sh" "$out" > "$out/tests.log" 2>&1 || { tail -20 "$out/tests.log"; exit 1; }
for pair in 'check-frame-rate cap-regression' 'check-launch-matrix launch-matrix'; do
  read -r testname report <<< "$pair"
  bash "$bundle/run-isolated-linux-tests.sh" "$out" bash -s < "$bundle/$testname.sh" > "$out/$report.tsv"
  diff -u "$bundle/results/$report.tsv" "$out/$report.tsv"
  printf '%s passed (%d)\n' "$testname" "$(( $(wc -l < "$out/$report.tsv") - 1 ))"
done
printf 'All %s Linux test scripts passed\n' "$(find "$out/linux/tests" -type f -name '*.sh' | wc -l)"
