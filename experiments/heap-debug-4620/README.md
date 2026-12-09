# D3D12 and Vulkan validation for pooled heap recovery

The fixture compares Larp baseline `fa29b64edab86746ee7b1dbbb99984b42e517077` with PR commit `bcfdd6225f319fea79d94911047900a781e06d39`. It injects HRESULTs at the pooled D3D12 `CreateHeap` call and uses the actual device for successful heap and resource creation. Each process permits at most one 128 MiB heap, runs production `heaps::tiles` and `heaps::buffer`, and verifies a zero live-heap count at teardown. The fixture uses no title data, GPU command submissions, induced device OOM, or DRED capture. [Larp #4620](https://github.com/larpcity/larp/pull/4620)

## Native Windows D3D12 Debug Layer

All six processes across the two MSVC jobs passed on Microsoft WARP `1414:008c`, `software=true`, with the Debug Layer enabled. The runner reported `d3d12SDKLayers.dll` version `10.0.26100.33648`. The packaged workflow and fixture are byte-for-byte copies from workflow commit `3f7255e20df765610f9d3105d77aa028a9212c39`. [Successful workflow run](https://github.com/cjt42554-crypto/larp/actions/runs/48303220198) · [Pinned workflow](https://github.com/cjt42554-crypto/larp/blob/3f7255e20df765610f9d3105d77aa028a9212c39/.github/workflows/native-heap-debug-4620.yml)

The startup storage filter excluded only `D3D12_MESSAGE_SEVERITY_INFO` (`3`) in each process. Its allow lists and its category and ID exclusions were empty. Each startup queue recorded nine INFO entries filtered, zero retained entries, and zero entries discarded by the queue limit. The startup filter allowed WARNING, ERROR and CORRUPTION messages, and none were recorded. [Baseline job](https://github.com/cjt42554-crypto/larp/actions/runs/48303220198/job/148300729692) · [PR job](https://github.com/cjt42554-crypto/larp/actions/runs/48303220198/job/148300729112)

After startup, the fixture uses empty storage and retrieval filters. Across all six fixture phases every stored message was retrieved, with zero newly denied messages, zero discards, and zero WARNING, ERROR or CORRUPTION messages. The INFO entries record resource and heap creation and destruction. The diagnostic counts cover the fixture through resource and heap teardown. [Per-phase counts](warp-observations.tsv) · [Native log excerpts](warp-evidence.txt) · [Microsoft InfoQueue filter reference](https://learn.microsoft.com/en-us/windows/win32/api/d3d12sdklayers/nf-d3d12sdklayers-id3d12infoqueue-pushemptystoragefilter)

| Scenario | Baseline heap / placed buffer / INFO count | PR heap / placed buffer / INFO count |
| --- | --- | --- |
| Retry after injected `E_OUTOFMEMORY` | 0 / none / 0 | 1 / 64 KiB / 6 |
| Existing space after injected `E_OUTOFMEMORY` | 1 / none / 4 | 1 / none / 4 |
| Healthy placed buffer | 1 / 64 KiB / 6 | 1 / 64 KiB / 6 |

The PR recovery case produced the same create and destroy message IDs as healthy placement. Both revisions and both paths released every heap the fixture created. The earlier workflow attempted to enforce zero cumulative denials despite the startup default filter. The successful rerun verifies the startup severity filter and counts fixture-phase denials separately. [Initial workflow run](https://github.com/cjt42554-crypto/larp/actions/runs/48301655000) · [Native log excerpts](warp-evidence.txt)

## Physical adapters

GE-Proton11-16 reported vkd3d-proton build `020fc9441762f67+` on AMD DXGI `1002:13c0` (RADV 26.2.4) and NVIDIA DXGI `10de:2d59` (580.178.4). Each process verified `software=false`.

| Check | Per adapter | Passes |
| --- | --- | ---: |
| Original recovery and existing-fit tests with the layer | Both revisions, both tests | 8/8 |
| Instrumented 64 KiB placed-buffer tests with the layer | Healthy placement on both revisions and placement after recovery on the candidate | 6/6 |
| Negative controls without the layer | Original tests on AMD baseline | 2/2 |

With the layer enabled, all 14 processes reported the loader inserting `VK_LAYER_KHRONOS_validation` into the instance and device dispatch chains. The vkd3d-proton initialization sentinel independently reported that the layer was loaded. Both no-layer controls had no insertion records and the sentinel reported absence. [vkd3d-proton sentinel](https://github.com/GloriousEggroll/vkd3d-proton/blob/020fc9441762f67a4176b702f47bfbf7a1972bb4/libs/vkd3d/device.c#L494-L587)

The baseline continued to refuse the default pool after the injected failure and made zero native heap calls in that scenario. The candidate made one successful native heap call after the wait and placed a real 64 KiB buffer in that heap. The separate full-heap test reused an existing lease on both revisions. Healthy placement on both revisions likewise used a single native heap. The diagnostic markers surround the same production `CreatePlacedResource` call in the healthy and recovery scenarios. The layer emitted zero diagnostics inside all six marked placement intervals. [Per-process counts](observations.tsv) · [Log excerpts](evidence.txt)

### Observed Vulkan diagnostics

| Adapter | Severity and message | Where it appeared |
| --- | --- | --- |
| AMD | ERROR `VUID-VkPhysicalDeviceProperties2-pNext-pNext` | Once during adapter discovery in every layer-enabled process, on both revisions. `VkStructureType` 1000573001 is `VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FAULT_PROPERTIES_KHR` in current Khronos headers and is absent from the 1.4.341 headers. |
| NVIDIA | ERROR `VUID-VkBufferUsageFlags2CreateInfo-usage-parameter` | In `vkGetDeviceBufferMemoryRequirements` at startup on both revisions. Also in vkd3d-proton's `vkCreateBuffer` before each real heap call returned, including baseline healthy allocation and candidate recovery. The message names `VK_BUFFER_USAGE_2_MEMORY_DECOMPRESSION_BIT_EXT` and requires `VK_EXT_memory_decompression`. |

The matched healthy-placement control accounts for the extra NVIDIA heap-creation diagnostic in the PR recovery run. The baseline recovery run itself makes no real heap call, while the ordinary baseline heap creation reports the same diagnostic as the recovered PR heap. Both VUIDs remain in the evidence. The Vulkan loader also logged `VK_INSTANCE_LAYERS` configuration warnings. Each DXVK process logged two OpenXR discovery warnings. One baseline AMD callback reported a shader-validation-cache read message. The two no-layer controls show the deliberate vkd3d-proton sentinel as an information callback before its missing-layer result. Vulkan validation warnings and loader errors were both zero across the supplied runs. [Current Vulkan-Headers](https://github.com/KhronosGroup/Vulkan-Headers/blob/main/include/vulkan/vulkan_core.h) · [Vulkan-Headers 1.4.341](https://github.com/KhronosGroup/Vulkan-Headers/blob/v1.4.341/include/vulkan/vulkan_core.h) · [Vulkan log excerpts](evidence.txt)

## Verify the evidence offline

From this directory, run `python3 verify.py` with Python 3.12 or later. It verifies every archived file, checks the Git blob IDs of the pinned workflow sources, regenerates both tables in memory from the excerpts, checks the phase counts and allocation outcomes, and confirms the timing of the matched NVIDIA diagnostic relative to `CreateHeap` returning. To also compare the retained native evidence against the GitHub job logs, pass them in baseline, PR order using `python3 verify.py --warp-logs baseline.log fixed.log`. The retained excerpts preserve diagnostic text, counts and message IDs and omit runner scaffolding and process-specific addresses.

## Reproduce on Linux

Use a clone containing both revisions, Python 3.12 or later, Rust 1.99.1 with the `x86_64-pc-windows-gnu` target, MinGW with a C++ compiler, and a Wine prefix with native vkd3d-proton D3D12 and DXVK DXGI. The build script stages disposable copies. The layer was extracted locally from Ubuntu's `vulkan-validationlayers_1.4.341.0-1_amd64.deb`, sha256 `2c17a34dd97c72ce819f4c8684fa5fea5a8ef1c689d6a8700f40fcf49d898df3` from Ubuntu's Apt package metadata. The extracted library sha256 was `ac0c52280c02c5ff4f3074b9a4d70159f69bd646e8b90f8ac36f17fffc54338f`. [Ubuntu package](https://archive.ubuntu.com/ubuntu/pool/universe/v/vulkan-validationlayers/vulkan-validationlayers_1.4.341.0-1_amd64.deb) · [Khronos Validation Layer configuration](https://vulkan.lunarg.com/doc/view/latest/linux/khronos_validation_layer.html)

```sh
dpkg-deb -x vulkan-validationlayers_1.4.341.0-1_amd64.deb /path/to/layer-root
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
bash build-controls.sh /path/to/larp /path/to/empty-build-dir
export HEAP_FIXTURE_DIR=/path/to/empty-build-dir
export HEAP_TEST_WINE=/path/to/wine
export HEAP_TEST_PREFIX=/path/to/test-prefix
export HEAP_LAYER_ROOT=/path/to/layer-root
export HEAP_RESULTS_DIR=/path/to/logs
for card in radeon nvidia; do
  for variant in baseline fixed; do
    bash run-layer.sh "$card" "$variant" layer
    bash run-layer.sh "$card" "$variant" layer healthy_placed_buffer_control
  done
done
bash run-layer.sh radeon baseline no-layer-control
```

Set `HEAP_TEST_ICD` if the Vulkan loader manifest differs from `/usr/share/vulkan/icd.d/radeon_icd.json` or `/usr/share/vulkan/icd.d/nvidia_icd.json`. The `original` rows in the included evidence came from the initial two-test fixture. The six `marked` rows use the included source with explicit placement markers. An original row can report successful placement with an empty marked interval.

## Reproduce on native Windows

The pinned workflow uses `windows-2025`, the MSVC Rust target, WARP, and `HEAP_D3D12_DEBUG=1`. To run manually from this package on native Windows, use the included `prepare.py` and `heap_recovery_fixture.rs` to stage the matching pinned Larp revision in a fresh directory. Set `HEAP_FAULT_VENDOR=1414`, set `HEAP_FAULT_EXPECT` to `baseline` or `fixed`, and set `HEAP_D3D12_DEBUG=1`. From each staged directory run the three tests shown in the workflow as separate processes. When the Debug Layer cannot be enabled, the fixture reports the interface HRESULT beside the functional WARP result. [Microsoft D3D12GetDebugInterface](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/nf-d3d12-d3d12getdebuginterface) · [Archived Windows workflow](native/.github/workflows/native-heap-debug-4620.yml)
