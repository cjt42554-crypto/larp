# WARP selection and ray bounds on main

The integration replay pins Larp main at `e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad`, WARP selection PR #4524 at `d8c422fa3f5a03ae8d284dbbf27d79c720ee01cb`, and ray bounds PR #4550 at `481f903fc9fd7ac02ee823fda63897f7cd2a237b`. Both patches merge individually and together. The four Git trees and the exact source fingerprints for the ray fixture are in `data/`. [Main](https://github.com/larpcity/larp/commit/e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad) · [#4524](https://github.com/larpcity/larp/pull/4524) · [#4550](https://github.com/larpcity/larp/pull/4550)

This replay used rustc 1.100.1 with MinGW-w64, the `x86_64-pc-windows-gnu` target and GE-Proton11-16. The physical Radeon `1002:13c0` ran RADV 26.2.4 and the RTX 5060 Laptop `10de:2d59` ran NVIDIA 620.73.4. Every ray capture records the enumerated DXGI PCI identifiers and adapter flags, DXVK / VKD3D-Proton build strings, and Microsoft DXV outcome. The original native Windows runs, including real Microsoft WARP, provide separate coverage. [Native WARP](https://github.com/cjt42554-crypto/larp/actions/runs/48267434580) · [Native ray replay](https://github.com/cjt42554-crypto/larp/actions/runs/48273599003) · [Main MSVC CI](https://github.com/larpcity/larp/actions/runs/48722357189/job/149771757487)

| Physical adapter | Shader library passes on main / #4524 / #4550 / both | Same failures on every tree | Ignored |
| --- | --- | ---: | ---: |
| Radeon | 160 / 161 / 161 / 162 | 5 | 4 |
| NVIDIA | 164 / 165 / 165 / 166 | 1 | 4 |

`data/suite-summary.tsv` preserves the names of all failing tests. Each approved PR adds one passing test on each adapter. DXVK reported returning the first physical adapter for its WARP enumeration, and #4524 rejected both adapters. `data/warp-selection.tsv` records both rejected PCI IDs and their adapter flags.

| Physical adapter | Runtime TMin differences on main → combined | Literal zero TMin differences on main → combined |
| --- | ---: | ---: |
| Radeon | 128/484 → 0/484 | 4/22 → 0/22 |
| NVIDIA | 128/484 → 0/484 | 4/22 → 0/22 |

The ray replay exercises the actual D3D12 guard and compares its validity decision and exact returned TMin. The same test module is present on main and the combined tree. Each invocation captured 484 grid rows and 27 named cases, for 4,088 raw readbacks. The literal zero fixture repeats each of the 22 distinct TMax values as the unused source TMin varies. For the range `[0x00000001, 0x00000001]`, main returns a valid guard with TMin bits `00000000`, while the combined tree returns TMin bits `00000001`. For the range `[0x00000000, 0x80000001]`, main returns a valid guard and the combined tree rejects the range. All eight emitted instances were accepted by Microsoft DXV. The separate TraceRayInline unit checks the actual TMin passed by the emitter. [Earlier synthetic fixtures and inputs](https://github.com/cjt42554-crypto/larp/tree/75b3aad5dd501dacdd7e8e17bdc87fe5e2996705/experiments/ray-extents-4505) · [DXR ray extents](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html#ray-extents)

## Check the saved data

Use Python 3.12 or newer and a SHA-256 utility. The verifier compares every candidate result word to an independent binary64 CPU oracle for the binary32 arguments. It also checks each baseline discrepancy count, the named witness words, DXGI flags, full suite results and the recorded DXV acceptances.

```sh
sha256sum --quiet -c SHA256SUMS
python3 verify.py
```

## Reproduce on physical GPUs

Use a Git clone that contains the three commits linked at the top. Fetch the two origin PR heads and the pinned base if the clone needs them. The script checks all produced tree and fixture fingerprints before building.

```sh
git -C /path/to/larp fetch origin e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad refs/pull/4524/head refs/pull/4550/head
python3 prepare.py /path/to/larp /path/to/new-replay
rustup toolchain install 1.100.1 --profile minimal --target x86_64-pc-windows-gnu
LARP_REPLAY_MINGW_BIN=/path/to/mingw/bin bash replay.sh build /path/to/new-replay
```

The MinGW directory should contain the `x86_64-w64-mingw32-gcc-posix`, `x86_64-w64-mingw32-g++-posix` and `x86_64-w64-mingw32-ar` executables. The runner also uses Bash, `jq`, `rg` and GNU `timeout`.

Use one initialized Wine prefix per adapter, configured for GE-Proton DXVK and VKD3D-Proton with the supplied `win64` native DXGI and D3D12 DLLs. Both prefixes must expose the Linux filesystem via Wine's default `Z:` drive. Supply Microsoft's x64 `dxv.exe` and `dxil.dll` together from the same SDK package. The exact DXV and DLL hashes from the captures are in `data/validator.tsv`.

```sh
export LARP_REPLAY_WINE=/path/to/GE-Proton/files/bin/wine
export LARP_REPLAY_DXV=/path/to/dxc/bin/x64/dxv.exe
LARP_REPLAY_PREFIX=/path/to/radeon-prefix LARP_REPLAY_ICD=/path/to/radeon_icd.json \
    bash replay.sh run /path/to/new-replay radeon
LARP_REPLAY_PREFIX=/path/to/nvidia-prefix LARP_REPLAY_ICD=/path/to/nvidia_icd.json \
    bash replay.sh run /path/to/new-replay nvidia
python3 capture.py /path/to/new-replay /path/to/new-replay/check-data
python3 verify.py /path/to/new-replay/check-data
```

The compiler and driver captures verify the test and fixture provenance. Counts can vary with hardware and driver changes. The final command checks the pinned device IDs and comparison results shown above. The upstream workflow runs for the two exact PR heads are separate from this replay. [#4524 upstream workflow](https://github.com/larpcity/larp/actions/runs/48268311569) · [#4550 upstream workflow](https://github.com/larpcity/larp/actions/runs/48276111918)
