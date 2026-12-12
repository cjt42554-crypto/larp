# What a warm-manifest miss costs in the test pipeline

[Issue #6171](https://github.com/larpcity/larp/issues/6171) concerns three settings that change how the runtime uses memory or schedules work. I tested the manifest lookup and the later driver-blob lookup separately. **On this NVIDIA setup, the alias-only change in [#6192](https://github.com/larpcity/larp/pull/6192) avoided the graphics description step. Reopening the saved driver blobs also worked on the unmodified build.** The experiment measures which calls ran. It has no elapsed-time or gameplay result.

## Device observations

I used a physical RTX 5060 Laptop GPU (`10de:2d59`), driver 620.73.4, GE-Proton11-16 and VKD3D-Proton on Linux. The tests were built with Rust 1.100.1 Windows GNU. Each of the two builds ran two series in opposite switch order, each starting with a new private store. Every step launched a new test process. There were 44 processes, 220 pipeline observations and 320 calls to the instrumented creation closures.

| Single change from the seed | Index on main | Index with #6192 | Graphics work on main | Graphics work with #6192 |
| --- | --- | --- | --- | --- |
| `LARP_ALIAS_SHARE` 0 → 1 | Miss | Hit | Describe, find on disk | Skip before description |
| `LARP_KEPT_MIPS_MB` 64 → 128 | Miss | Miss | Describe, find on disk | Describe, find on disk |
| `LARP_FG_MIDFRAME` 0 → 1 | Miss | Miss | Describe, find on disk | Describe, find on disk |

Each row covers three graphics cases and two compute cases in each series. For these changes the graphics warm step made zero driver creation calls. Compute warming was modeled as a resident request. Every route then made a separate resident request. The **84 creation calls with cached bytes** across these three changes all succeeded. No callback retried with an empty blob. Names and the device directory remained stable per route. The three graphics payloads each had 15,344 bytes. Both compute payloads had 7,872 bytes.

Across all switches and controls there were 20 cold calls, 20 more calls with a blob in the seed processes and 280 calls with a blob in the 40 subsequent processes. All succeeded. The runner checked that no file in the seeded store changed as it reopened. The table covers LARP-provided cached bytes and D3D12 call results. It cannot establish what work the driver performed internally.

- [Device operations](results/driver.tsv) and [creation calls](results/callbacks.tsv) join on arm, repetition, sequence, phase and route. `skip` is an early return from the index decision. `passed` indicates the later on-disk shortcut after description. `bytes` is the persisted payload length in the first table and the bytes offered to creation in the second.
- [Instrumentation](driver_build.py) and [test body](physical.rs) use the real indirect pipeline for the driver scope, `HostPipeline::make_on`, root serialization, blob naming, header validation and actual creation callbacks. The shaders are [fixed DXIL inputs](fixtures.hlsl) and [two compute variants](compute.hlsl) supplied through test-only shader constructors. The pixel and target-format controls change the graphics PSO name. The second compute entry changes its shader. No draw or dispatch is needed.
- The explicit device is selected by a single NVIDIA ICD, and its adapter identity is checked. No cross-device cache or RADV blob loading was tested. There was no native Windows run.

## How the index is isolated

[The manifest hook](manifest.rs) takes the production filtered process environment, translation settings and directory name. The other identity components, including executable identity and title keys, are deterministic fixture values. Comparisons are **within each build**. Each route has one private encoded record. The fixture calls the real decoder and warm decision with mode On. It does not load an application manifest or execute a real title's residency policy. In particular, changing a translation switch while supplying the same shader bytes says nothing about reuse after a real retranslation.

- [The device-free probe](names.rs) exercised production `GraphicsState::describe`, `blobs::name`, `path_of`, pending-request handling and warm-or-make logic. A fake creation closure used a known payload and checked the bytes. All 66 processes ran under Wine, with no active Vulkan ICD. The Windows and Wine folders in this arm are synthetic layouts. Changing a driver identifier changed the folder alone.
- [792 path observations](results/paths.tsv) cover graphics, quad mask, rectangles, mesh, no pixel shader and compute. [462 alternate names](results/controls.tsv) cover root, sampler placement, pixel bytes, stage order, kind, target format and compute bytes. All 13 names were distinct and stayed stable within each input. On the three switches, main and the scoped trial each took 60 graphics description paths and 12 resident loads. The alias trial took 20 early skips, 40 descriptions and 12 resident loads. No reopen needed the fake cold callback.
- [Exact overrides](run.py) include two known runtime controls, an unclassified key, host float and shader loop limit. Host float changed the settings digest on the explicit NVIDIA path. The loop limit changed it on both paths. None of the three target switches changed the settings digest.
- [Build inputs](results/inputs.tsv) use [main b0cef1a4](https://github.com/larpcity/larp/commit/b0cef1a4ae7044af7ddee5930e637b1a1209e860), main merged with #6192 at `4b92c07c` and main merged with [#5983](https://github.com/larpcity/larp/pull/5983) at `033221e4`. The v2 trial held its entry scope fixed. It tests what a header miss does to an otherwise matching record. [Device builds](results/device-inputs.tsv) cover main and #6192 only. The receipt fields are arm, source commit or merge tree, the ordered source hashes returned by the corresponding installer, and executable SHA-256.
- Two independent uninstrumented trial merges used the reduced [#6194](https://github.com/larpcity/larp/pull/6194) at `37829777`. [#5983 plus #6194](results/scope-names.txt) passed 22 manifest and four page tests. [#6192 plus #6194](results/alias-names.txt) passed 16 manifest and four page tests. In both [merged trees](results/merges.txt) the manifest source equals the other branch's version.

## Reproduce

Use Python 3.12+, Git, GNU tar, sha256sum and Bash. From this directory the first two commands verify the data offline. An optional local Git clone containing the commits in [build.py](build.py) and [recheck.py](recheck.py) also lets the verifier reconstruct the merge and fixture sources. These scripts use temporary exports and never check out a branch.

```sh
sha256sum --check --quiet SHA256SUMS
python3 -B verify.py
python3 -B verify.py "$repo"
```

For a new run set absolute paths for `repo`, a fresh `out`, `DXC`, `DXV`, `MANIFEST_WINE` and a disposable `MANIFEST_WINEPREFIX`. Install the Rust Windows GNU target, the offline dependency cache, POSIX MinGW and Xvfb. For the device part also provide `DEVICE_PREFIX` with native VKD3D-Proton D3D12/D3D12Core and DXGI libraries and the host root mapped to Z, plus `NVIDIA_DRIVER` pointing to the NVIDIA ICD. The hardware assertions and expected payload sizes are specific to this capture.

```bash
set -euo pipefail
mkdir "$out"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
export CC_x86_64_pc_windows_gnu=x86_64-w64-mingw32-gcc-posix
export CXX_x86_64_pc_windows_gnu=x86_64-w64-mingw32-g++-posix
export AR_x86_64_pc_windows_gnu=x86_64-w64-mingw32-ar
bash assemble.sh "$out/shaders"
(cd "$out/shaders" && sha256sum --check --quiet shader-inputs.txt root-compute.txt)
cmp shader-inputs.txt "$out/shaders/shader-inputs.txt"
cmp root-compute.txt "$out/shaders/root-compute.txt"
python3 -B recheck.py "$repo" "$out" >"$out/merges.txt"
python3 -B build.py "$repo" "$out" >"$out/inputs.tsv"
python3 -B run.py "$out"
python3 -B driver_build.py "$repo" "$out" >"$out/device-inputs.tsv"
python3 -B device_run.py "$out"
python3 -B capture.py "$out" "$out/fresh"
for table in paths controls driver callbacks
do
    cmp "results/$table.tsv" "$out/fresh/$table.tsv"
done
```

Exact digest comparison requires the same shader compiler, runtime and driver. A change in these inputs can change the tables. Review the underlying decisions independently on a different system. Only text, generated inputs and sanitized numerical observations are included. AI-assisted.
