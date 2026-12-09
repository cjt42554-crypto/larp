#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
fixture="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exe="$(realpath "${1:?pass the built Rust test executable}")"
guests="$(realpath "${2:?pass the generated guest programs}")"
out="$(realpath -m "${3:?pass a new output directory}")"
mode="${4:?choose amd, nvidia, or emit}"
mkdir "$out"
export MED3_DYNAMIC_GUEST="$guests" MED3_DYNAMIC_OUTPUT="$out" LARP_HOST_FLOAT=0
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info
export WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
unset MED3_DYNAMIC_EMIT_ONLY
case "$mode" in
    amd) export MED3_DYNAMIC_PCI="${MED3_DYNAMIC_PCI:-1002:13c0}" ;;
    nvidia) export MED3_DYNAMIC_PCI="${MED3_DYNAMIC_PCI:-10de:2d59}" ;;
    emit) export MED3_DYNAMIC_EMIT_ONLY=1 ;;
    *) exit 2 ;;
esac
cd "$out"
"${MED3_WINE:-wine}" "$exe" --exact --ignored --nocapture --test-threads=1 \
    emit::buffer_tests::gpu::med3_dynamic_probe::probe_dynamic_ieee > console.log 2>&1
if [[ "$mode" != emit ]]; then
    python3 -B "$fixture/score.py" "$out"
fi
