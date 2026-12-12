# Point-sampler coordinate lowering on Wine D3D12

This bundle contains paired GPU timestamp durations and physical sampler address readbacks for synthetic GFX10 point-sampling shaders. The shader compiler is built from one pinned Larp revision with versioned test and lowering overlays. The measurements cover one Radeon adapter using RADV and one NVIDIA adapter. [Timing](TIMING.md), [address checks](ADDRESS.md), and [capture audit](AUDIT.md) describe the workload, comparison formulas, and scope of each result.

[A second full build and physical run](repeat/README.md) reproduced the same DXIL, bindings and readback rows. Across 57,344 measured pairs in the two captures, the longer dispatches showed more consistent paired medians. Use `python3 -B tools/verify_rebuild.py` for the cross-check of both captures. These are synthetic Wine D3D12 workloads. The evidence package adds no default shader behavior. AI-assisted.

## Recompute the published tables offline

Run from the bundle root with Python 3.10 or newer. The first two commands read the included text evidence, with no GPU or compiler needed.

```sh
mkdir -p verify-output
python3 -B tools/verify_timing.py evidence verify-output
python3 -B tools/verify_address.py evidence verify-output/address.tsv
diff -ru results verify-output
python3 -B proof/proof.py
```

The timing verifier recalculates the statistics from the individual tick durations. It also reconstructs and hashes the expected texture output for every saved readback record. The address verifier checks the full captured input matrix, equality between recorded signed and variant outputs, and a rational oracle for the finite inputs inside the guard. [Arithmetic model](proof/README.md).

## Regenerate the benchmark source

Use a local Git object store containing the two commits below. Fetch both objects into the same checkout if necessary. The source step reads the pinned objects, with working-tree contents independent of the export.

- Production source at `482e8b0c5bed5f2e41fd5c0429158e9e852e144e` from the Larp upstream. [Pinned production commit](https://github.com/larpcity/larp/commit/482e8b0c5bed5f2e41fd5c0429158e9e852e144e)
- Public timing fixture and signed helper predecessor at `1dc42e523717596690a1a5430f0733b062cddb97`, reachable from `research/point-sampler-radv-4426`. [Pinned fixture predecessor](https://github.com/cjt42554-crypto/larp/commit/1dc42e523717596690a1a5430f0733b062cddb97)

The source verifier confirms the predecessor's helper and timing fixture relationship, regenerates the overlays, and checks every source hash in [source-inputs.tsv](evidence/source-inputs.tsv). Passing `--output` with a new directory additionally exports one source tree, all role overlays, and four synthetic guest programs. Use Python 3.12 or newer for the tar extraction. The default assembler input is the recorded LLVM text encoding, which reconstructs the exact bytes. Pass `--clang clang` to assemble the included `.s` files using local LLVM and check for byte equality. [Guest input hashes](evidence/guest-inputs.tsv).

```sh
export GIT_NO_LAZY_FETCH=1
python3 -B tools/prepare.py larp-checkout
python3 -B tools/prepare.py larp-checkout --output replay-work
```

The primary build includes `biased`, `signed`, `high`, `narrow`, `imul`, `insert`, `recip`, `plainbits`, and the common `wide` replay executable. The `reuse16` overlay exists for the excluded historical audit. [Variant recipes](tools/prepare.py).

## Rerun the synthetic GPU harness

Provide the Rust 1.100.1 toolchain and its `x86_64-pc-windows-gnu` target, cached Cargo dependencies for the pinned lockfile, the POSIX MinGW linker, Linux `dxc` and `dxv`, and a Windows `dxil.dll` for the fixture. The build script sets the captured static-link and `uuid` linker arguments and builds the library tests. `POINT_MINGW`, `POINT_JOBS`, and `DXC` can point to local tool installations.

```sh
bash tools/build.sh replay-work
```

For capture, set `MIP_WINEPREFIX` to a provisioned Wine prefix with the GE-Proton DXVK and vkd3d-proton DLLs, `MIP_WINE` to its Wine command or wrapper, `MIP_DXC` and `MIP_DXV` to the Linux tools, and `MIP_WINDOWS_DXIL` to the Windows validator DLL. Set `POINT_RADV_ICD` and `POINT_NVIDIA_ICD` to the local Vulkan driver JSON files. The fixtures assert adapter PCI IDs `1002:13c0` and `10de:2d59`, with the original guest wave settings of 64 and 32 respectively. `POINT_CPU_LIST` is an optional affinity list for `taskset`. The capture driver uses Bash, `ripgrep`, and GNU coreutils.

```sh
bash tools/capture.sh replay-work emit
bash tools/capture.sh replay-work time
bash tools/capture.sh replay-work address
python3 -B tools/collect.py replay-work/wide replay-work/matches replay-evidence
mkdir -p replay-results
python3 -B tools/verify_timing.py replay-evidence replay-results
python3 -B tools/verify_address.py replay-evidence replay-results/address.tsv
```

Emission requests a disabled physical ICD, validates the generated DXIL and seals the containers and matching binding descriptions. The physical timing phase checks the seals before launching the same replay executable for both arms. The address phase launches each variant's own test executable against its signed baseline and validates the emitted candidate address shaders. The collector retains numeric evidence and fingerprints. Compare `timing-containers.tsv` between captures to compare DXIL bytes, operation counts and input bindings. Performance deltas are observations from a given capture. The environment and timing limits are in the [capture audit](AUDIT.md).
