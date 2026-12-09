# Official VKD3D-Proton 3.2 startup control

The same Windows-GNU smoke binary from Larp commit [2d024bc6](https://github.com/cjt42554-crypto/larp/commit/2d024bc6e2d0391e7f0c959b6b25b77eeec68d92) initialized the production host singleton and read its actual precision flag. It checked the physical adapter through the live D3D12 device's LUID and confirmed Wine in both processes. The archived production sources and appended read-only test have independent SHA-256 fingerprints. [Source and executable fingerprints](source-v32.tsv)

A new isolated GE-Proton11-16 Wine prefix used the official x64 D3D12 binaries from release 3.2 with GE's DXGI. The release archive digest matched GitHub, Wine traced the native D3D12Core, and both processes reported VKD3D-Proton `16ff748bd71a866`. [Official release](https://github.com/HansKristian-Work/vkd3d-proton/releases/tag/v3.2) · [Runtime SHA-256](dlls-v32.sha256)

| Physical adapter | Startup selection | Submitted calibration DXIL |
| --- | --- | ---: |
| AMD `1002:13c0`, RADV 26.2.4 | Precise | 2 |
| NVIDIA `10de:2d59`, driver 580.178.04 | Ordinary | 0 |

The AMD probe DXIL and generated SPIR-V are byte-identical to the GE VKD3D-Proton startup captures. In both cases the marked module's `Fma` has `NoContraction`. The ordinary module's `Fma` has no such decoration. Both official v3.2 SPIR-V modules passed Vulkan 1.3 validation. NVIDIA produced no shader dump in its isolated smoke process. [Host observations](host-v32.tsv) · [Shader fingerprints](probe-v32.tsv)
