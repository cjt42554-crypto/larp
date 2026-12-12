#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
sha256sum -c evidence/SHA256SUMS
python3 benchmark.py summarize evidence/cpu-samples.tsv | diff -u evidence/cpu-summary.tsv -
python3 benchmark.py summarize evidence/repeat-samples.tsv | diff -u evidence/repeat-summary.tsv -
for role in base head; do
    grep -F 'test result: ok. 8 passed; 0 failed;' "evidence/programmable-$role.log"
    grep -F 'test result: ok. 3 passed; 0 failed;' "evidence/virtual-$role.log"
done
