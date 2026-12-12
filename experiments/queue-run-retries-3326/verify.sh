#!/usr/bin/env bash
# Recompute both sets of benchmark tables. An optional checkout also enables the native planner tests.
set -euo pipefail
kit="$(cd "$(dirname "$0")" && pwd)"
if [[ $# -gt 0 ]];then repo="$(realpath -e "$1")";fi
cd "$kit"
sha256sum -c --quiet SHA256SUMS
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
for cpu in 11 29;do
    for series in cpu stock-cpu stock-replica;do
        name="$series-$cpu"
        options=()
        if [[ $series != cpu ]];then options=(--stock);fi
        python3 -B analyze.py "${options[@]}" "$name/samples.tsv" "$out/$name" >"$out/$name.txt"
        diff -qr "$name" "$out/$name"
    done
done
python3 -B - <<'PY'
import csv
from pathlib import Path
from itertools import product
if not __debug__:
    raise RuntimeError("Run with Python assertions enabled")
for filename, expected in [("suites.tsv",{"reference":6,"early":6,"filtered":7,"both":7}),
                           ("main-suites.tsv",{"tip":3,"stack":7})]:
    data=list(csv.DictReader(Path(filename).open(),delimiter="\t"))
    assert len(data)==3*len(expected)
    assert {(d["arm"],d["adapter_id"]) for d in data} == set(product(expected,["no-gpu","1002:13c0","10de:2d59"]))
    for row in data:
        assert row["failed"] == row["ignored"] == "0"
        assert int(row["passed"]) == (1 if row["suite"]=="suspend" else expected[row["arm"]])
print("All 28,224 timing observations and the six sets of suite receipts checked.")
PY
if [[ $# -gt 0 ]];then
   python3 -B source_check.py "$repo" |cmp stages.txt -
   python3 -B assemble.py "$repo" "$out/probe" |cmp identities.txt -
   python3 -B stock.py "$repo" "$out/main" |cmp stock-identities.txt -
   python3 -B oracle/verify.py "$repo" "$out/oracle"
   diff -qr "$out/oracle" oracle/reference
   echo "Verified the pinned source variants, oracle, and negative controls."
fi
