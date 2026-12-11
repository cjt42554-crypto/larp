# Single-mip cube sampling on Wine

Both the series parent and #2180 return the sole visible mip on valid one-mip cube views. A synthetic cube with one physical mip matches the independent DXC sample in all six cases on each device. Three legal single-mip views of a three-mip cube match DXC in all 18 cases per device. These views start at physical mip 0, 1, and 2. Explicit LOD 0, 1 and 2 select the same sole mip for both +X and −X. The sampler allows LODs from 0 through 2. [Result table](summary.tsv) · [D3D12 cube SRV contract](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/ns-d3d12-d3d12_texcube_srv)

As controls, a three-mip view and a two-mip view of the same synthetic data exercise 12 cases per device. The series parent agrees with DXC on all 12. The PR agrees on 4 and reads the first view-relative mip on the other 8. For the two-mip view beginning at physical mip 1, requesting either LOD 1 or LOD 2 selects physical mip 2 on the parent and physical mip 1 on the PR. This includes a valid shader request that is larger than the mip count exposed by the view. [Earlier valid multi-mip control](https://github.com/larpcity/larp/pull/2180#issuecomment-7553255281)

The emitted guest shaders have the same byte hashes as the earlier test. Microsoft DXV accepted both and the independently compiled HLSL control. Offline guest containers and the containers submitted in all four physical runs match byte for byte. In the parent shader, `dx.op.sampleLevel.f32` takes its LOD from the fourth root constant. The PR shader uses literal zero. [Hashes and compiler excerpts](compiler)

All textures contain authored colors and all descriptors are valid. This isolates explicit LOD sampling after a correctly bounded view has been bound. It leaves the host descriptor repair and the original scene comparison to separate tests. [Author's proposed descriptor-only comparison](https://github.com/larpcity/larp/pull/2180#issuecomment-7476873754) · [Review feedback](https://github.com/larpcity/larp/pull/2180#pullrequestreview-6218127732)

## Devices and builds

- Series parent `0a1635a746cadb8a1ea15ed93be82703ea229801` and exact PR head `203963dfa70f12c572f8b3c379b07d60209b25fb`.
- Radeon `1002:13c0` on RADV 26.2.4 and RTX 5060 Laptop `10de:2d59` on NVIDIA 620.73.04. Both used GE-Proton11-16 and VKD3D-Proton build `020fc9441762f67+`.
- Rust 1.99.1 with the Windows GNU target, MinGW-w64 POSIX, and Microsoft DXC / DXV 1.10.2611.19.

## Replay

Use a writable copy of the package and a Git repository containing both revisions. The build script archives each revision and adds the test-only fixture. Set the appropriate MinGW compiler and linker for the Windows GNU Rust target. Prepare an isolated Wine prefix with the stated D3D12 runtime, export `CUBE_MIP_WINE` and `CUBE_MIP_WINEPREFIX`, and make the target GPU's Vulkan ICD available. The runner verifies the specific PCI IDs in the results. Use it from a fresh copy to keep the archived samples unchanged.

```sh
bash build.sh /path/to/larp.git
for side in base pr; do
    bash run.sh emit "$side"
    dxv -o "offline/$side/verified.dxil" "offline/$side/guest.dxil"
    cmp "offline/$side/guest.dxil" "offline/$side/verified.dxil"
done
for gpu in radeon nvidia; do
    for side in base pr; do
        bash run.sh "$gpu" "$side"
        cmp "offline/$side/guest.dxil" "physical/$gpu/$side/guest.dxil"
    done
done
python3 -B compare.py physical
```

To independently score the archived raw rows, run the last command in the package directory. It checks all 144 captured rows against the view-range oracle and the declared physical adapter.
