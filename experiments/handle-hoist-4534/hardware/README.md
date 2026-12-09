# D3D12 resource readbacks

The same exact PR head, `cc98dd3e20e52b4d59e089b989d2a3f217254a03`, emitted the shaders with optimizer masks 127 and 255. Their difference is the proposed handle-hoisting pass. Microsoft `dxv` 1.10.2611.19 accepted all 22 containers. Regeneration from a separate checkout produced the same SHA-256 for every container, both before and after validation. [Shader hashes](shaders.sha256)

| Physical adapter | Shader waves | Written dwords | Untouched sentinel dwords | Mismatches |
| --- | --- | ---: | ---: | ---: |
| AMD RADV RAPHAEL_MENDOCINO `1002:13c0`, Mesa 26.2.4 | 32, 64 | 11,584 | 15,360 | 0 |
| RTX 5060 Laptop `10de:2d59`, driver 580.178.04 | 32 | 3,904 | 5,120 | 0 |

The adapter identity comes from the actual D3D12 device's DXGI LUID. Both returned flags `0x0`. The test used Windows GNU Rust 1.99.1 under GE-Proton11-16 on Linux 7.0.0-44-generic with Wine 11.0 Staging, DXVK `a541938e36e0587`, and VKD3D-Proton `020fc9441762f67+`. The selected adapter was isolated by its Vulkan ICD. [Per-fixture totals](summary.tsv) · [All readbacks](readbacks) · [Hashes by adapter, fixture, wave and mask](readback-hashes.tsv)

Seven shader-visible, directly indexed raw SRVs each hold 512 unsigned words. A root CBV chooses a uniform descriptor from slots 0–3. Each read returns a deterministic value derived from its descriptor slot and element offset. The diamond variants use one lane-dependent branch with either a uniform or a varying descriptor index. The two counted variants dispatch four groups with zero to three iterations. Each group writes to its own region of the root UAV. The mixed loop reads the uniform slot, a separate iteration-dependent slot in 4–6, and an explicitly non-uniform slot. Comparing the untouched sentinel words also checks the zero-trip group.

The 32-lane regional control uses descriptor slot 0 in the even branch and slot 1 in the odd branch. The index is uniform among the lanes executing either branch. The pass lifts the two bound handle calls into a single entry-block call. Both configurations matched the independent reference in all 32 lanes on each device. The measurement records the behavior of the tested drivers on these shader fixtures.

## Reproduce

Use a public `larpcity/larp` Git checkout containing the pinned PR commit. If needed, fetch `refs/pull/4534/head` from upstream and confirm the printed commit. These commands use absolute paths for the experiment and scratch roots. Python 3.12 or later is needed for the Git archive extraction.

```sh
mkdir -p "$scratch"
python3 "$experiment/prepare.py" "$repo" "$scratch/source"
cd "$scratch/source"
cargo +1.99.1 build --locked -p larp-shader --bin hoist-gpu-emit --release
python3 "$experiment/emit.py" target/release/hoist-gpu-emit "$dxv" "$scratch/dxil"
cmp "$experiment/shaders.sha256" "$scratch/dxil/shaders.sha256"
```

On native Windows, build the emitter and validator fixture for the host, use `hoist-gpu-emit.exe`, and set a fresh output path before running the test from the prepared source checkout. Set `HOIST_GPU_VENDOR` to hexadecimal `1002` or `10de` for the default physical D3D12 adapter.

```powershell
$env:HOIST_GPU_DXIL = "$scratch/dxil/verified"
$env:HOIST_GPU_VENDOR = '1002'
$env:HOIST_GPU_RESULTS = "$scratch/radeon.tsv"
$env:HOIST_GPU_REGION = '1'
cargo test --locked -p larp-shader --lib emit::buffer_tests::gpu::hoist_gpu::read_hoisted_heaps -- --ignored --exact --nocapture
```

For the recorded Wine setup, cross-build the Windows GNU test executable with `--target x86_64-pc-windows-gnu --no-run`. Run it in an existing D3D12-capable DXVK/VKD3D-Proton prefix with the test name and its arguments, Wine-accessible absolute paths for the two variables, and `VK_DRIVER_FILES` set to the intended adapter's ICD. Use a fresh TSV path for each run.

```sh
python3 "$experiment/check_readbacks.py" "$scratch/radeon.tsv" "$scratch/nvidia.tsv"
python3 "$experiment/check_readbacks.py" --digests "$scratch/radeon.tsv" "$scratch/nvidia.tsv"
```

The checker independently computes the expected dword at each output position and checks record completeness. Each grouped hash covers the actual returned dwords encoded as little-endian `u32`, in ascending uniform slot and output dword order. The per-file [SHA-256 manifest](readback-file-hashes.sha256) covers each complete text table.
