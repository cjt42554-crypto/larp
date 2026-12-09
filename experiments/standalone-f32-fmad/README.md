# Standalone D3D12 FP32 MAD readback

The witness `3f800001 × 3f800001 + bf800002` yields `00000000` with ordinary HLSL `mad` and `28800000` with `precise mad` on AMD RADV 26.2.4 and official VKD3D-Proton 3.2. The explicit precise multiply followed by add yields `00000000`. All operands and results are binary32 words in hexadecimal.

The C++ runner uses Windows SDK D3D12 and DXGI interfaces. It sets four root constants per dispatch and writes each result to a distinct word in a raw UAV. It reads 51 finite inputs from `inputs.tsv`, or runs only the witness with `--witness`. Each input is compared with exact, independently rounded fused and separate results. The two models agree for 14 inputs and differ for 37.

| Runtime and physical GPU | Ordinary `mad` fused matches | `precise mad` fused matches | Explicit precise multiply then add fused matches |
| --- | ---: | ---: | ---: |
| Official 3.2 and AMD `1002:13c0` | 14/51 | 51/51 | 14/51 |
| Official 3.2 and NVIDIA `10de:2d59` | 51/51 | 51/51 | 14/51 |
| GE-Proton11-16 and AMD | 14/51 | 51/51 | 14/51 |
| GE-Proton11-16 and NVIDIA | 51/51 | 51/51 | 14/51 |
| Official 3.1 and AMD | 14/51 | 14/51 | 14/51 |
| Official 3.1 and NVIDIA | 51/51 | 14/51 | 14/51 |

Microsoft DXC/DXV 1.10.2611.19 produced and validated the three signed Shader Model 6.0 containers. Both HLSL `mad` variants emit the same DXIL `FMad` opcode 46, and the precise variant attaches `!dx.precise !{i32 1}`. Official 3.2 produces SPIR-V `GLSL.std.450 Fma` for both variants and decorates the precise result with `NoContraction`. For each adapter the 3.2 and GE captures are byte-identical. In 3.1, precise `mad` produces `OpFMul` and `OpFAdd` with `NoContraction` on both. All 18 captures, nine distinct SPIR-V binaries, passed SPIRV-Tools v2026.1 validation for Vulkan 1.3. [Microsoft HLSL `mad` documentation](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/mad)

The official 3.2 asset has SHA-256 `48c7bec7ce0846d045d97998a66a9d1a34bc7643ef6dae75a3cb81e810d08d9b`. Its loaded build was `16ff748bd71a866`. The GE build was `020fc9441762f67+` and the official 3.1 build was `4522cc1a8b1347f`. The two devices were AMD `1002:13c0` with RADV 26.2.4 and NVIDIA RTX 5060 Laptop GPU `10de:2d59` with driver 580.178.04. The runs used disposable Wine prefixes. The Wine executable and DXGI DLL came from GE-Proton11-16 in all three runtime configurations. For NVIDIA the script sets DXVK's `dxgi.hideNvidiaGpu = False` so DXGI exposes the physical adapter's PCI ID. All readbacks used default VKD3D arithmetic options. A separate dump-enabled phase produced byte-identical result files. [Official VKD3D-Proton 3.2 asset](https://github.com/HansKristian-Work/vkd3d-proton/releases/tag/v3.2) · [Official 3.1 asset](https://github.com/HansKristian-Work/vkd3d-proton/releases/tag/v3.1)

## Build and run

On Linux, the following commands use Linux DXC/DXV and a MinGW-w64 C++ compiler. Run them in a writable copy of this directory. The following scripts assume an unpacked GE-Proton `files` directory and the official VKD3D-Proton 3.2 release archive. A 3.1 archive as the fourth argument to `prepare-prefixes.sh` also creates its comparison prefix. Each `run-wine.sh` invocation runs a default phase and a separate diagnostic capture phase.

```sh
bash build-dxil.sh /absolute/path/to/dxc /absolute/path/to/dxv
sha256sum -c results/dxil.sha256
x86_64-w64-mingw32-g++ -std=c++17 -O2 -static readback.cpp -o fma-readback.exe -ld3d12 -ldxgi -luuid
bash prepare-prefixes.sh /path/to/GE-Proton/files /path/to/vkd3d-proton-3.2.tar.zst ./runs
bash run-wine.sh /path/to/GE-Proton/files ./runs ./fma-readback.exe ./dxil ./inputs.tsv v32 radeon
bash run-wine.sh /path/to/GE-Proton/files ./runs ./fma-readback.exe ./dxil ./inputs.tsv v32 nvidia
python3 inspect_spirv.py ./dxil ./runs/v32-radeon-capture/dump ./v32-radeon-spvasm
python3 score.py ./runs/v32-{radeon,nvidia}-default/readback.tsv
```

`FMA_ICD_DIR` can point to a different directory containing the `radeon_icd.json` and `nvidia_icd.json` manifests. The first optional argument after the input to the executable is the hexadecimal DXGI vendor ID. On Windows, compile from a Developer Command Prompt with the Windows SDK. Compile `probe.hlsl` using `dxc.exe -T cs_6_0 -E main -O3`. The three output filenames and defines are `mad.dxil` with no define, `precise-mad.dxil` with `-D PRECISE_MAD=1`, and `precise-separate.dxil` with `-D PRECISE_SEPARATE=1`. Validate each container with `dxv.exe` and save them in `dxil`.

```bat
cl /std:c++17 /EHsc /O2 /Fe:fma-readback.exe readback.cpp /link d3d12.lib dxgi.lib dxguid.lib
fma-readback.exe dxil --witness
fma-readback.exe dxil inputs.tsv > readback.tsv
```

## Evidence

- [Expected results for all 51 inputs](results/expected.tsv) and the [six device/runtime summaries](results/summary.tsv). The 153 result words of each run are in [readbacks](results/readbacks/).
- [Exact loaded DLL paths and SHA-256 hashes](results/loaded-modules.tsv), [runtime log extract](results/runtime-extract.txt), and [default/capture readback hashes](results/readback-hashes.tsv).
- [DXIL disassemblies](results/dxil/), [captured SPIR-V disassemblies](results/spvasm/), and the [byte-matched module validation index](results/spirv-index.tsv).

The supplemental [Larp device selection table](larp-calibration/host-v32.tsv) records the tested mitigation on the same official v3.2 runtime. The independent D3D12 program above can be built and run by itself. The displayed DXC assembly omits trailing whitespace. AI-assisted fixture and analysis.

The saved readback rows use LF line endings. The SHA-256 entries in `results/readback-hashes.tsv` refer to the original Windows CRLF bytes. Restoring CRLF in each of the six tables reproduces the recorded binary hash. The numerical columns are unchanged.
