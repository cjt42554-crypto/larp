# Wine cube mip readback for larp PR #2180

The Wine path in `203963dfa70f12c572f8b3c379b07d60209b25fb` ignores a legal explicit cube LOD on both tested adapters. Each GPU read the requested mip in all ten cases at the parent `0a1635a746cadb8a1ea15ed93be82703ea229801`. The PR read the first mip exposed by the view in all ten cases. The six nonzero requests changed and the four LOD-zero controls matched the parent. Independently compiled DXC HLSL selected all requested mips on both GPUs at both revisions. This covers the valid nonzero-LOD Wine case asked for in [review 6218127732](https://github.com/larpcity/larp/pull/2180#pullrequestreview-6218127732).

The author described this behavior as deliberate and requested a controlled in-game comparison of the descriptor clamp alone with the clamp plus the rewrite. These synthetic reads quantify the rewrite's effect on a populated cube mip chain. [Author's scope and A/B discussion](https://github.com/larpcity/larp/pull/2180#issuecomment-7476873754)

| Cube SRV | Face | Explicit LOD | Parent and DXC | PR under Wine |
| --- | --- | ---: | ---: | ---: |
| Physical mips 0–2 | +X | 0 | 16 | 16 |
| Physical mips 0–2 | +X | 1 | 32 | 16 |
| Physical mips 0–2 | +X | 2 | 48 | 16 |
| Physical mips 1–2 | +X | 0 | 32 | 32 |
| Physical mips 1–2 | +X | 1 | 48 | 32 |

The −X face used each number plus one, with identical mip selection. For example, `MostDetailedMip=1` and view-relative LOD 1 returned the physical mip 2 color 48 at the parent and with DXC. The PR returned 32 from physical mip 1. That distinguishes view-relative LOD 0 from physical-resource mip 0.

## Fixture and checks

The test fills all six faces of a square 8×8 `DXGI_FORMAT_R32_FLOAT` cube with three mips. Each face and mip has its own exact binary32 value. The two `D3D12_TEXCUBE_SRV` views use `(MostDetailedMip, MipLevels)` of `(0, 3)` and `(1, 2)`. The sampler has clamp addressing, point minification, magnification and mip selection, zero bias and a LOD interval of `[0, 2]`. Every sampled LOD lies inside its view. The guest dispatch feeds center-of-face coordinates and the explicit LOD through root constants into `image_sample_l` using the ordinary larp translation. Shader Model 6.6 DXC HLSL independently samples the same heap descriptor and root constants. The Python audit uses a fixed table of six exact float bit patterns and verifies all ten distinct cases for each revision and adapter. [D3D12 cube SRV fields](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/ns-d3d12-d3d12_texcube_srv)

The device check requires the Wine `ntdll` export and the requested hardware DXGI PCI ID. The runs used AMD Radeon integrated graphics `1002:13c0` with RADV 26.2.4 and an NVIDIA GeForce RTX 5060 Laptop GPU `10de:2d59` with driver 580.178.4. The prefix used GE-Proton 11-16 and vkd3d-proton build `020fc9441762f67+`.

DXV accepted both translated shaders and the HLSL control. The container dispatched on each device exactly matched its corresponding offline Wine emission. The disassemblies show a `TextureCube` at descriptor heap slot 1 and one `dx.op.sampleLevel.f32`. The parent supplies the float from root-constant dword 3 as LOD. The PR emits literal `0.0` there. Both use an owned raw UAV at heap slot 0 with a zero table entry. The test probes shader lowering with valid D3D12 views and does not exercise the PR's handling of out-of-range descriptor fields or the reported reflection symptom.

## Replay

Fetch [PR #2180](https://github.com/larpcity/larp/pull/2180), then prepare clean checkouts at the two exact revisions above. Use `install_probe.py` once per checkout. It adds only a test module and exposes one optional cube descriptor in the existing Windows compute-test harness. Set `CUBE_MIP_WINE` and `CUBE_MIP_WINEPREFIX` to a prepared Wine/VKD3D runtime. The runner below expects each Windows-GNU test build in the local `target-base` and `target-pr` directories. Set `CARGO_TARGET_DIR` accordingly when building the two `larp-shader` test executables for `x86_64-pc-windows-gnu` with the repository's pinned Rust and a compatible MinGW toolchain. Use the PCI IDs and ICDs appropriate for the target adapters in `run.sh`.

```bash
python3 install_probe.py path/to/clean-parent
python3 install_probe.py path/to/clean-pr-head
dxc -T cs_6_6 -E main -O3 -Fo control.dxil control.hlsl
for side in base pr; do
    bash run.sh emit "$side"
    dxv -o "offline/$side/verified.dxil" "offline/$side/guest.dxil"
    cmp "offline/$side/guest.dxil" "offline/$side/verified.dxil"
    dxc -dumpbin "offline/$side/guest.dxil" > "offline/$side/guest.ll"
done
for adapter in radeon nvidia; do
    for side in base pr; do
        bash run.sh "$adapter" "$side"
        cmp "offline/$side/guest.dxil" "physical/$adapter/$side/guest.dxil"
    done
    python3 audit.py "physical/$adapter/base/rows.tsv" "physical/$adapter/pr/rows.tsv"
done
```

Pre-recorded rows are in `physical/`, the disassemblies (trailing whitespace trimmed) and host bindings in `offline/`, and DXIL validator results and adapter provenance in `verification.txt`. The replay builds its shaders from the fixture and uses no supplied shader binary or game assets.
