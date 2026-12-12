#!/usr/bin/env bash
set -euo pipefail

bundle="$(cd -- "$(dirname -- "$0")" && pwd)"
source_repo="$(cd -- "${1:?local Larp checkout}" && pwd)"
out="${2:?output folder}"
mkdir -p -- "$out"
out="$(realpath -- "$out")"
for arm in 145c1169 06e452d9 f21a0d60 buffered 4649-exact-pcm 4649-preserve-pcm; do
    folder="$out/$arm"
    mkdir -p -- "$folder"
    git -C "$source_repo" archive 145c1169 crates/larp-formats/src | tar -x -C "$folder"
    files="$folder/crates/larp-formats/src"
    cp -- "$bundle/source/$arm.rs" "$files/xma.rs"
    rustc +1.100.1 --edition 2024 --test -Copt-level=1 -Cdebuginfo=0 \
        "$files/lib.rs" -o "$folder/formats.exe"
    "$folder/formats.exe" --test-threads=1 > "$folder/formats.log"
    rg '^test result: ok\.' "$folder/formats.log"
    if [[ "$arm" == buffered ]]; then
        cat "$bundle/buffer-checks.rs" >> "$files/xma.rs"
        rustc +1.100.1 --edition 2024 --test -Copt-level=2 -Cdebuginfo=0 \
            "$files/lib.rs" -o "$folder/buffer-checks.exe"
        "$folder/buffer-checks.exe" --exact xma::buffered_reader_probe::all_buffer_offsets_tail_sizes_and_cursor_transitions \
            --nocapture > "$folder/buffer-checks.log"
        rg '^buffered reader |^test result: ok\. 1 passed;' "$folder/buffer-checks.log"
        mutated="$folder/mutated"
        mkdir -p "$mutated"
        cp -r -- "$files" "$mutated/src"
        # Suppress an unnecessary refill by injecting stale cached state. A
        # cache invalidation is semantically safe, so mutate the invalidated
        # branch to retain its cached contents and cursor from the old position.
        python3 -B - "$mutated/src/xma.rs" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
start = source.index("    fn skip(&mut self, n: usize)")
end = source.index("    #[inline", start + 10)
path.write_text(source[:start] + "    fn skip(&mut self, n: usize) {\n        self.pos += n;\n    }\n\n" + source[end:])
PY
        rustc +1.100.1 --edition 2024 --test -Copt-level=2 -Cdebuginfo=0 \
            "$mutated/src/lib.rs" -o "$mutated/buffer-checks.exe"
        code=0
        "$mutated/buffer-checks.exe" --exact xma::buffered_reader_probe::all_buffer_offsets_tail_sizes_and_cursor_transitions \
            --nocapture > "$mutated/buffer-checks.log" 2>&1 || code=$?
        [[ "$code" == 101 ]]
        rg '^test result: FAILED\. 0 passed; 1 failed;' "$mutated/buffer-checks.log"
    fi
done
