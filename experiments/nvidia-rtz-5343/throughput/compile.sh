#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

work="$(cd -- "${RTZ_WORK_DIR:?set the directory used with prepare.py --work-dir}" && pwd)"
cargo_command=(cargo)
rustc_command=(rustc)
if [[ -n "${RTZ_RUST_TOOLCHAIN:-}" ]]; then
    cargo_command+=("+$RTZ_RUST_TOOLCHAIN")
    rustc_command+=("+$RTZ_RUST_TOOLCHAIN")
fi

export CARGO_TARGET_DIR="$work/target-head"
export CARGO_PROFILE_TEST_DEBUG=0 CARGO_INCREMENTAL=0
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="${CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER:-x86_64-w64-mingw32-gcc}"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="${CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS:--Clink-arg=-static -Clink-arg=-luuid}"
export CC_x86_64_pc_windows_gnu="${CC_x86_64_pc_windows_gnu:-$CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER}"
export CXX_x86_64_pc_windows_gnu="${CXX_x86_64_pc_windows_gnu:-x86_64-w64-mingw32-g++}"
export AR_x86_64_pc_windows_gnu="${AR_x86_64_pc_windows_gnu:-x86_64-w64-mingw32-ar}"

cd "$work/source-head"
"${rustc_command[@]}" -vV > "$work/toolchain-head.log"
"${cargo_command[@]}" test --locked -j "${RTZ_BUILD_JOBS:-2}" --target x86_64-pc-windows-gnu \
    -p larp-shader --lib --no-run --message-format json > "$work/build-head.json"

python3 - "$work" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

work = Path(sys.argv[1])
executables = set()
with (work / "build-head.json").open() as build:
    for line in build:
        record = json.loads(line)
        if (record["reason"] == "compiler-artifact"
            and record["target"]["name"] == "larp_shader"
            and record["profile"]["test"]
            and record["executable"]):
            executables.add(Path(record["executable"]))
if len(executables) != 1:
    raise SystemExit("The build must produce exactly one larp-shader test executable.")
exe, = executables
(work / "exe-head.path").write_text(f"{exe}\n")
(work / "exe-head.sha256").write_text(f"{hashlib.sha256(exe.read_bytes()).hexdigest()}  {exe}\n")
print(f"Built {exe}")
PY
