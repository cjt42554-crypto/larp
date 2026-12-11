#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
hip_path="${PROBE_HIP_PATH:-$PWD/tooling/usr}"
device_libs="${PROBE_DEVICE_LIBS:-$hip_path/lib/llvm-21/lib/clang/21/amdgcn/bitcode}"
clang="${PROBE_CLANG:-clang++-21}"
linker="${PROBE_LLD:-lld}"
objdump="${PROBE_OBJDUMP:-llvm-objdump-21}"

"$clang" -x hip --cuda-device-only --offload-arch=gfx1036 -Xarch_device -mwavefrontsize32 \
    --hip-path="$hip_path" --rocm-device-lib-path="$device_libs" -O2 -S point.hip -o point.s
"$clang" --target=amdgcn-amd-amdhsa -mcpu=gfx1036 -mno-wavefrontsize64 -c point.s -o point.o
"$linker" -flavor gnu -shared point.o -o point.hsaco
"$objdump" --mcpu=gfx1036 -d point.hsaco > point.dis
"$clang" -std=c++20 -Wall -Wextra -Werror -ffp-contract=off -O2 -D__HIP_PLATFORM_AMD__ -isystem "$hip_path/include" \
    probe.cpp -Wl,-l:libamdhip64.so.7 -o point-host
