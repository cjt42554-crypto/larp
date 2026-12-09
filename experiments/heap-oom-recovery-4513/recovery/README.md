# Pooled D3D12 heap recovery after an injected OOM

This comparison uses Larp baseline `fa29b64edab86746ee7b1dbbb99984b42e517077` and candidate `bcfdd6225f319fea79d94911047900a781e06d39` for #4513 item 2. A compile-time test hook substitutes selected HRESULTs at the existing `ID3D12Device::CreateHeap` call. Calls without an injected error use the original D3D12 method and heap descriptor. Both scenarios enter through production `heaps::tiles`, and the main scenario also calls production `heaps::buffer` after recovery. [Upstream issue](https://github.com/larpcity/larp/issues/4513) · [D3D12 CreateHeap contract](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/nf-d3d12-id3d12device-createheap)

## Physical device results

All eight scenarios passed under GE-Proton11-16 with vkd3d-proton base `020fc9441762f67`. DXGI verified the AMD `1002:13c0` or NVIDIA `10de:2d59` as a hardware adapter in each process.

| Adapter | Baseline after the wait | Candidate after the wait | Candidate elapsed from initial request through returned lease |
| --- | --- | --- | ---: |
| AMD RADV 26.2.4 | Refused. Zero driver calls | One actual 128 MiB heap returned | 1.100765 seconds |
| NVIDIA 580.178.04 | Refused. Zero driver calls | One actual 128 MiB heap returned | 1.102167 seconds |

The first default-pool `CreateHeap` returns injected `E_OUTOFMEMORY` (0x8007000e). The immediate same-kind request returns without reaching CreateHeap. During the cooldown, an upload-kind request independently reaches the hook and returns injected `DXGI_ERROR_UNSUPPORTED` (0x887a0004). The test waits 1.1 seconds after that attempt. The upload pool still refuses a heap on either revision, while the fixed default pool makes one real successful creation. The recovered heap subsequently provides a second 64 KiB tile lease and a real 64 KiB placed buffer without another heap creation. [Recovery trace](recovery.tsv)

The separate reuse scenario fills one real heap with four 32 MiB tile leases. The first attempt to grow the full pool receives the injected OOM. After freeing one lease, a fresh 64 KiB lease reuses that exact offset on both revisions and both cards. Each process with a real allocation releases its one heap at teardown. The live heap count finishes at zero. [Full traces](observations.txt)

The error HRESULTs come from the fault hook. Heap creation, placed-resource creation, and object identity checks use the actual device. The repro uses a maximum of one 128 MiB heap per process, no command submissions, and no title data. The elapsed time covers the recovery sequence, including the intentional sleep.

## Reproduce

Use a Git clone containing both exact revisions, Python 3.12+, and a Rust toolchain compatible with the pinned workspace. The Python prepare script creates a disposable source copy and changes only the fault-hook call site and test module. Fetch `fix/retry-transient-pooled-heap` from `https://github.com/cjt42554-crypto/larp.git` to obtain the tested candidate.

```sh
python3 prepare.py /path/to/larp src-baseline
python3 prepare.py /path/to/larp src-fixed --revision bcfdd6225f319fea79d94911047900a781e06d39
# Alternative to the second line when the clone only has fa29b64:
```

### Linux with Wine

Use the Windows GNU Rust target, 64-bit MinGW with a C++ compiler, and a Wine prefix containing the native vkd3d-proton D3D12 and DXVK DXGI DLLs. Set `HEAP_TEST_WINE` to a chosen Wine or Proton executable when necessary. A multi-adapter machine can use `HEAP_TEST_ICD` to point at each adapter's Vulkan loader manifest.

```sh
rustup target add x86_64-pc-windows-gnu
# For MinGW, include the UUID import library used by the D3D12MA C++ shim.
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
bash build.sh baseline
bash build.sh fixed
export HEAP_TEST_PREFIX=/path/to/test-prefix
for variant in baseline fixed; do
  HEAP_TEST_ICD=/path/to/radeon_icd.json bash run.sh "$variant" radeon
  HEAP_TEST_ICD=/path/to/nvidia_icd.json bash run.sh "$variant" nvidia
done
```

### Native Windows with WARP

Set `HEAP_FAULT_VENDOR=1414`, and set `HEAP_FAULT_EXPECT` to `baseline` or `fixed` for the source snapshot being tested. Run from that snapshot. The test requests WARP explicitly and checks its DXGI software flag and vendor. The native verification job additionally requires the device line `DEVICE 1414:008c software=true`. Each scenario runs in a fresh process.

```powershell
cargo test --locked -p larp-gpu --lib heaps::heap_recovery_fixture::injected_transient_oom_then_retry -- --ignored --exact --nocapture --test-threads=1
cargo test --locked -p larp-gpu --lib heaps::heap_recovery_fixture::existing_fit_survives_transient_oom -- --ignored --exact --nocapture --test-threads=1
```
