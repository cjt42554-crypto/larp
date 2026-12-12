#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

work=$(realpath -e "${1:?set the prepared work directory}")
shift
if (($# == 0)); then set -- biased signed high narrow imul insert recip plainbits wide; fi
mingw=${POINT_MINGW:-x86_64-w64-mingw32-gcc-posix}
export CARGO_TARGET_DIR="$work/target" CARGO_PROFILE_TEST_DEBUG=0 CARGO_INCREMENTAL=0
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="$mingw"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
export CC_x86_64_pc_windows_gnu="$mingw" CXX_x86_64_pc_windows_gnu="${CXX_x86_64_pc_windows_gnu:-${mingw/gcc/g++}}"
export DXC=${DXC:-dxc}
mkdir -p "$work/bin" "$work/build-logs"
cd "$work/source"
emit=crates/larp-shader/src/emit

for role in "$@"; do
    case "$role" in biased|signed|high|narrow|imul|insert|recip|plainbits|wide|reuse16) ;; *) exit 2 ;; esac
    cp "$work/overlays/$role/lower.rs" "$emit/lower.rs"
    cp "$work/overlays/$role/mip_timing.rs" "$emit/buffer_tests/gpu/mip_timing.rs"
    manifest="$work/build-logs/$role.jsonl"
    if ! cargo +1.100.1 test --locked --offline -j "${POINT_JOBS:-3}" --target x86_64-pc-windows-gnu \
         -p larp-shader --lib --no-run --message-format=json >"$manifest" 2>"$work/build-logs/$role.log"; then
        tail -24 "$work/build-logs/$role.log"
        exit 1
    fi
    exe=$(python3 -B - "$manifest" <<'PY'
import json
import sys
from pathlib import Path

records = (json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines())
exe, = [r["executable"] for r in records if r.get("reason") == "compiler-artifact"
        and r["target"]["name"] == "larp_shader" and r["profile"]["test"] and r.get("executable") and not r["fresh"]]
print(exe)
PY
    )
    cp "$exe" "$work/bin/$role.exe"
    sha256sum "$work/bin/$role.exe"
done
