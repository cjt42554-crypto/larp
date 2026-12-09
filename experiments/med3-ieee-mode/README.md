# RDNA2 `V_MED3_F32` and `MODE.IEEE`

Setting the guest's IEEE bit changes the native RDNA2 result for signaling NaNs. On the same AMD device, Larp's current production translation emits identical DXIL for a program that sets the bit, clears it, or leaves it alone. This experiment uses ordinary synthetic GPU arithmetic with dynamic operands.

## Reproduced results

The inputs and result are raw binary32 hex words. These cases use native FP32 flush-input/flush-output mode.

| Inputs in operand order | Native IEEE=0 | Native IEEE=1 | Larp DXIL |
| --- | --- | --- | --- |
| `7f812345 bf800000 3f800000` | `bf800000` | `3f800000` | `bf800000` |
| `bf800000 3f800000 7f812345` | `bf800000` | `7fc12345` | `bf800000` |
| `7f812345 80000000 00000000` | `80000000` | `00000000` | `80000000` |
| `7fc12345 80000000 00000000` | `80000000` | `80000000` | `80000000` |

With native input flushing enabled, IEEE=0 gives 173/185 exact matches to the DXIL. The other 12 pairs are NaNs with different bits. Native IEEE=1 gives 147 exact matches, 10 NaN-representation differences, and 28 observable differences. The last group comprises 18 NaN-versus-number results, six zero signs, two finite signs, and two infinity signs. Allowing native subnormal inputs under IEEE=0 adds 36 subnormal-versus-zero results. All six orderings of each tested quiet NaN with `-0` and `+0` produce `-0` in both paths. See `results/summary.tsv`.

Native arithmetic bits agree between physical wave32 and wave64. The probe verifies the widths through the per-invocation lane counter. All 5,920 rows match a reference built from separate native min/max instructions. It uses `min(min(a,b),c)` if any input is NaN and `max(min(a,b),min(max(a,b),c))` otherwise. The `DX10_CLAMP` setting leaves these unmodified opcodes unchanged in the measured cases. Native denorm presets 0 and 2 give the same MED3 results, as do presets 1 and 3.

AMD defines `V_MED3_F32` on NaNs as the ordered `V_MIN3_F32` reduction. IEEE-enabled `V_MIN_F32` quiets and propagates a signaling NaN before its usual NaN selection. A signaling NaN in the first pair with a numeric third operand therefore returns the third operand. A signaling NaN in the third position can return a quiet NaN. DXIL `FMin` returns the other operand when exactly one operand is a NaN. The table reports the native quiet-NaN payloads observed on this device. [AMD median and ordered reduction](https://docs.amd.com/api/khub/documents/Et~wpu9g~Ffl7d9q0QZ~Og/content#page=178) · [AMD `V_MIN_F32`](https://docs.amd.com/api/khub/documents/Et~wpu9g~Ffl7d9q0QZ~Og/content#page=140) · [Microsoft DXIL `FMin`](https://github.com/microsoft/DirectXShaderCompiler/blob/main/docs/DXIL.rst#fmin)

The HIP kernel descriptor sets `COMPUTE_PGM_RSRC1` bit 23 through `.amdhsa_ieee_mode`, which initializes the wave's `MODE.IEEE` bit 9. The documented `s_setreg_imm32_b32 hwreg(HW_REG_MODE, 9, 1), 1` instruction updates that bit for the executing wave. The explicit control starts each wave in the opposite mode and changes it before the same arithmetic. It verifies MODE=0xC0 and 0x2C0 respectively. All 740 arithmetic rows match the corresponding descriptor-only results. [LLVM AMDGPU kernel descriptor](https://releases.llvm.org/12.0.0/docs/AMDGPUUsage.html#amdgpu-amdhsa-compute-pgm-rsrc1-gfx6-gfx10-table) · [AMD MODE fields](https://docs.amd.com/api/khub/documents/Et~wpu9g~Ffl7d9q0QZ~Og/content#page=24) · [AMD scalar register access](https://docs.amd.com/api/khub/documents/Et~wpu9g~Ffl7d9q0QZ~Og/content#page=45)

At Larp `fa29b64edab86746ee7b1dbbb99984b42e517077`, the compute-stage parser reads `COMPUTE_PGM_RSRC2` and the guest wave flag. The explicit MODE writes disappear during lowering. The source comment about record `+0x44` describes `FLOAT_MODE`, which carries rounding and denormal controls. The separate initial IEEE bit of a title's guest shader and any effect on rendering remain undetermined. [Larp compute-stage parser](https://github.com/larpcity/larp/blob/fa29b64edab86746ee7b1dbbb99984b42e517077/crates/larp-shader/src/native.rs#L581) · [Larp FP16 mode tracking](https://github.com/larpcity/larp/blob/fa29b64edab86746ee7b1dbbb99984b42e517077/crates/larp-shader/src/emit/lower.rs#L750) · [Larp scalar lowering](https://github.com/larpcity/larp/blob/fa29b64edab86746ee7b1dbbb99984b42e517077/crates/larp-shader/src/emit/lower.rs#L7943)

## Reproduce the native measurement

Use Linux, Python 3, Clang 21 with AMDGPU enabled, LLVM `llvm-objdump` and LLD, and a HIP 7 runtime on AMD `1002:13c0`. The runtime probe checks PCI identity, MODE fields, and physical lane numbers. `build.py` verifies the opcodes in the generated disassembly. The fixture was compiled with Ubuntu Clang 21.1.8 and run with HIP runtime version 70152801. The source is an original synthetic fixture under GPL-3.0-or-later.

```sh
python3 build.py --clang clang++-21 --lld /path/to/lld --objdump llvm-objdump-21
python3 hip_readback.py --output hip.tsv
python3 build.py --clang clang++-21 --lld /path/to/lld --objdump llvm-objdump-21 \
  --explicit-ieee --out build-explicit
python3 hip_readback.py --build build-explicit --output hip-explicit.tsv
python3 analyze.py --native hip.tsv --explicit hip-explicit.tsv
```

The Rust toolchain's `rust-lld` also works. The recorded native ELF hashes identify the measured artifacts. Clang's HIP compilation-unit identifier can make that hash path-dependent. `results/` preserves the raw readback and original native object manifest.

## Reproduce the Larp measurement

`prepare.py` exports the pinned Larp source into a separate directory, adds a test module, and writes `cases.tsv` beside the checkout. Dynamic raw root constants pass through the production GFX10-to-DXIL path. The test reads one raw UAV dword per case. A copy shader checks that all input bit patterns survive the fixture's ABI, including signaling NaNs. Both guest wave selections use `[1,1,1]` compute groups. Physical width is measured separately by the native HIP probe.

```sh
git clone https://github.com/larpcity/larp.git larp
python3 prepare.py larp translation/checkout
```

On Windows, run `cargo +1.99.1 test --locked -p larp-shader --lib --no-run` from `translation/checkout`. On Linux, set `MED3_LARP_REPO`, `MED3_MINGW`, and `MED3_SYSROOT` to your clone, MinGW-w64 POSIX binaries, and Rust 1.99.1 Windows GNU sysroot respectively, then run `bash build_dxil.sh`.

Run the test executable from `translation` with `LARP_HOST_FLOAT=0` and `MED3_PROBE_DIR=.`. The ignored filter `emit_explicit_med3_ieee` runs without a GPU and writes DXIL to `MED3_PROBE_OUTPUT`. Set `MED3_PROBE_OUTPUT=amd` and `MED3_PROBE_PCI=1002:13c0` for the ignored `probe_dynamic_med3` hardware test. Pass `--ignored --nocapture --test-threads=1`. The measured hardware path used GE-Proton11-16 with VKD3D-Proton `020fc9441762f67+` and RADV 26.2.4.

All six containers pass Microsoft DXV 1.10.2611.19. The output is identical across guest wave flags and IEEE settings. It is 2,680 bytes with SHA-256 `633b171fde482e14076b8ee311044c2af1b2c5faec00989e56579b248b12f735`. Disassembly shows `FMin` and `FMax` calls and integer NaN tests. The identical DXIL connects the baseline physical readback to the explicit IEEE tests.

```sh
python3 analyze.py --native hip.tsv --explicit hip-explicit.tsv \
  --translated translation/amd/dxil.tsv
```

## Recheck the saved readbacks

```bash
sha256sum --check SHA256SUMS
python3 analyze.py --native results/hip.tsv \
  --explicit results/hip-explicit.tsv \
  --translated results/dxil.tsv | diff -u results/summary.tsv -
```

The [HIP mode readback](results/native-explicit.txt), [physical D3D12 output log](results/dxil-device.txt) and [explicit-mode DXIL emission log](results/dxil-emission.txt) are the console output from these synthetic runs. For a standard Linux cross build, put MinGW-w64 and jq on PATH, install the Rust Windows GNU target and point `MED3_LARP_REPO` at the Larp clone. `MED3_SYSROOT` optionally selects a separately installed compatible Rust sysroot.
