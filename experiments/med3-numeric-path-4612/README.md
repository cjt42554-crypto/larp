# Direct GPU cost of explicit IEEE MED3

The reference is unmodified Larp `9e67deae61b30935407fdf248085f8a98af71c78`. The candidate is `d2a832c2823b5bc3e89e78c1a4511b95309e3ef5`, which generates structured control flow for numeric inputs and the ordered IEEE NaN case. Each timing dispatch uses the same 32 dynamic guest MED3 operations and the same root constants on both sides. The mixed input uses one signaling-NaN lane per 32. In that case the reference and candidate have distinct expected result words because they implement different NaN behavior.

Each cell checks all four output dwords on each of 65,536 lanes against an independent integer-based reference for its revision. Two paired runs per device used 12 warmup pairs and 48 measured pairs per cell. Pair order alternates AB and BA, with the second run starting opposite the first. The table gives the range of the two runs' medians of individual paired percentage changes. Negative values mean shorter GPU time. [Raw pairs](results/raw-pairs.tsv) · [Full summary](results/summary.tsv)

| Physical adapter | Finite dependency | Finite throughput | Mixed dependency | Mixed throughput |
| --- | ---: | ---: | ---: | ---: |
| AMD RADV wave64 | −5.98% to −5.97% | −6.19% to −6.17% | +58.17% to +58.19% | +62.03% to +62.08% |
| NVIDIA RTX 5060 Laptop wave32 | +51.41% to +51.61% | +31.37% to +33.03% | +77.11% to +77.82% | +77.11% to +77.42% |

The direct comparison covers the GPU cost of the corrected translation on these synthetic shaders. Both adapters use D3D12 through GE-Proton with VKD3D-Proton. Game frame time, title NaN rates, and driver compilation time remain unmeasured. [Device identities](results/devices.tsv) · [Result hashes against the independent oracle](results/oracle-readback.tsv)

## Exact commit verification

The exact optimized commit emitted all **242** containers from the tested structured variant byte for byte. The matrix includes 13 instruction shapes, three IEEE settings, two guest wave flags and three host profiles, plus eight timestamp shaders. Microsoft DXV independently validated each of the 37 distinct optimized containers. Real VKD3D SPIR-V passed the Vulkan 1.3 validator and retained 32 conditional branches and selection merges per structured timing shader. [Emission comparison](results/exact-emission.tsv) · [DXV checks](results/dxv.tsv) · [SPIR-V checks](results/spirv.tsv)

## Reproduce

Use a checkout that contains both exact commits, Python 3, `jq`, Clang 21 with AMDGPU assembly support, Rust 1.99.1 with the Windows GNU target, and MinGW-w64 POSIX. Set `MED3_MINGW` to the toolchain's binary directory and `MED3_SYSROOT` to its Rust sysroot. Set `MED3_WINE` and `MED3_WINEPREFIX` to the executable and a prepared prefix for the same GE-Proton D3D12 stack. Set `MED3_DXV` to the Microsoft validator executable to verify each emitted container.

```sh
package=/path/to/this/package
checkout=/path/to/larp
scratch=/path/to/a/new/scratch-directory
bash "$package/build.sh" "$checkout" "$scratch"

for gpu in radeon nvidia; do
    bash "$package/run.sh" "$scratch" emit "$gpu"
    for width in 32 64; do
        bash "$package/run.sh" "$scratch" matrix "$gpu" "$width" 0
        if [ "$gpu" = nvidia ]; then
            bash "$package/run.sh" "$scratch" matrix "$gpu" "$width" 4
        fi
    done
    bash "$package/run.sh" "$scratch" measure "$gpu" 0
    bash "$package/run.sh" "$scratch" measure "$gpu" 1
done

python3 "$package/audit.py" --capture "$scratch/results" --results "$scratch/summary"
python3 "$package/spirv.py" "$scratch/results" "$scratch/base/emitted" "$scratch/optimized/emitted"
```

`audit.py` without arguments recreates the saved timing summary from the supplied timestamp pairs. `compare_emission.py EXACT_OUTPUT TESTED_STRUCTURED_OUTPUT` checks byte equality when both offline capture trees are available. The supplied artifact contains their digest comparison. A clean run of the packaged build and emit commands reproduced all 250 baseline and optimized timing and matrix containers byte for byte. [Source hashes](results/sources.tsv) · [Runtime DLL hashes](results/runtime-dlls.sha256) · [Run evidence](results/run-evidence.txt)
