#!/usr/bin/env bash
set -euo pipefail
kit="$(cd "$(dirname "$0")" && pwd)"
args=()
if [[ $# -gt 0 ]];then args=(--repo "$(realpath -e "$1")");fi
cd "$kit"
sha256sum --check --quiet SHA256SUMS
out="$(mktemp -d)"
trap 'rm -rf -- "$out"' EXIT
python3 -B dsp/summarize.py --out "$out/baseline" "${args[@]}"
diff -qr dsp/review "$out/baseline"
python3 -B density/audit.py --out "$out/variants"
diff -qr density/review "$out/variants"
python3 -B - <<'PY'
import csv
from pathlib import Path

def rows(path):
    with Path(path).open() as file:
        return list(csv.DictReader(file, delimiter="\t"))

if not __debug__:
    raise RuntimeError("Enable assertions")
pcm = rows("pcm/evidence/pcm.tsv")
assert len(pcm) == 21
for arm in ["4649-head", "4649-fixed", "2818-head"]:
    samples = [x for x in pcm if x["arm"] == arm]
    assert sorted(int(r["pairs"]) for r in samples) == [7, 8, 9, 10, 15, 16, 17]
    for r in samples:
        v, t = divmod(int(r["pairs"]), 8)
        assert (int(r["vector_pairs"]), int(r["tail_pairs"])) == (8*v, t)
        assert r["scalar_pair"] == "641,-641"
        original = arm == "4649-head"
        assert int(r["mismatching_pairs"]) == (8*v if original else 0)
        first = 640 if original and v else 641
        last = 640 if original and v and not t else 641
        assert [int(r[k]) for k in ("first_left","first_right","last_left","last_right")] == [first, -first, last, -last]
runs = rows("pcm/evidence/library.tsv")
assert len(runs) == 9
assert {(r["arm"], r["target"]) for r in runs} == {
    (a,t) for a in ("4649-head","4649-fixed","2818-head") for t in ("linux","wine","scalar")}
for r in runs:
    error = r["arm"] == "4649-head" and r["target"] != "scalar"
    assert int(r["exit"]) == (101 if error else 0)
    assert int(r["failed"]) == int(error)
    assert int(r["passed"]) == (1 if r["target"] == "scalar" else
        {"4649-head":63,"4649-fixed":65,"2818-head":76}[r["arm"]])
suites = rows("integration/suites.tsv")
observed = {(r["arm"],r["crate"]):tuple(int(r[k]) for k in ("passed","failed","ignored")) for r in suites}
assert len(suites)==len(observed)==6
assert observed == {
    ("original","larp-formats"):(88,0,6), ("original","larp-hle"):(590,0,9),
    ("head","larp-formats"):(63,0,4), ("head","larp-hle"):(356,1,8),
    ("rebased","larp-formats"):(91,0,6), ("rebased","larp-hle"):(591,0,9)}
probe = rows("integration/parity.tsv")
fields = ("partitions","sparse","peak","relative_peak","rms","relative_rms","snr_db")
assert len(probe) == 12
for r in probe:
    assert 0 <= float(r["relative_peak"]) <= 5e-5 and 0 <= float(r["relative_rms"]) <= 2e-5
observed = [[tuple(r[k] for k in fields) for r in probe if r["source"] == a] for a in ("head","rebased")]
assert observed[0] == observed[1] and len(observed[0]) == 6
assert [x[:2] for x in observed[0]] == [
    ("12","false"),("64","false"),("257","false"),("257","true"),("1024","false"),("6000","false")]
print("Verified all PCM boundary, dispatch and integration tables, including the recorded failure.")
PY
