#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
sha256sum -c evidence/SHA256SUMS
python3 benchmark.py summarize evidence/cpu-samples.tsv | diff -u evidence/cpu-summary.tsv -
for role in base head; do
    rg 'test result: ok\. 6 passed; 0 failed;' "evidence/programmable-$role.log"
    rg 'test result: ok\. 2 passed; 0 failed;' "evidence/virtual-$role.log"
done
