# Point sampler readback around the #4426 cutoff

On the tested Radeon system with RADV 26.2.4, ordinary `SampleLevel` agrees with the PC RDNA2 point-rounding reference throughout this fixture. Adding `1/512` of a texel in the translated shader advances an extra set of coordinates into the next texel. The same explicit addition in independent DXC HLSL produces the same readback. All ten LOD setups select the expected mip on both adapters.

| Test setup | Existing rows wrong (of 1,760) | Expanded rows wrong (of 3,160) |
|---|---:|---:|
| Radeon, parent or unlisted main | 0 | 0 |
| Radeon, listed merge or main | 548 | 1,050 |
| NVIDIA, parent or unlisted main | 988 | 1,536 |
| NVIDIA, listed merge or main | 0 | 476 |
| Either adapter, explicit texel center using ordinary f32 multiplication | 0 | 198 |

The original coordinates are the five classes in the upstream test. The additional classes are ordinary texel centers and the nearest binary32 value to each `n - 1/512` threshold, with the adjacent float on either side. Every extra NVIDIA disagreement in the listed path and every explicit-center disagreement is from these adjacent-float threshold cases. The baseline and all controls read a synthetic R32_FLOAT row whose value encodes both the mip and the texel as `1024*mip + x`. [Upstream GPU regression test](https://github.com/larpcity/larp/blob/e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad/crates/larp-shader/src/emit/buffer_tests.rs#L939-L1013)

For the first RADV failure, `u=0x3c4c5f92` with width 80 is at `0.99791660904884338` in texel coordinates. The exact scaled coordinate after adding `1/512` is `0.99986973404884338`, which still falls below the integer edge and inside the host's rounding range. The native sampler and unshifted D3D control read texel 0. Both translated and independent shifted D3D variants read texel 1. [Coordinate lowering](https://github.com/larpcity/larp/blob/e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad/crates/larp-shader/src/emit/lower.rs#L16529-L16604)

## Source and hardware

| Fixture role | Larp tree |
|---|---|
| `parent` | `dd35cab6e9cf743085a9e9ea82806a4a6f2e0303`, first parent of the merge into main |
| `merged` | `d2a4b68a1e474bbfcee51f5a15c2d481c7d34416`, #4426 merge commit with shader sources byte-identical to outer merge `659cc5b17bd53cdfcc5ebe7c0837ac465a998e0b` |
| `main` | pinned release merge `e04f8f0a108ae3a6e666ea76eb5fa9ef39d7bfad` |
| `center` | same pinned main with the coordinate expression changed to `((floor(f32(u*w) + 1/512) + 0.5) / w)` |

The original GPU test also fails at later upstream head `7d241d313c2535e1538cb0ab6d183909b0262a72`. A clean build of that tree reads texel 1 at `u=0.012473958` and reports 548 wrong reads on each test label. Under this Proton stack the `hardware` and `warp` labels both use the physical Radeon.

`guest_plain` and `guest_listed` exercise the translator with the scoped by-hash lowerer off and on. The parent pre-dates that lowerer. `dxc_plain`, `dxc_shifted`, and `dxc_center` exercise the corresponding independent Windows compute shaders. The replay adds its own test module and mip-marked fixture to each pinned tree. It uses only synthetic coordinates, shader instructions and surfaces. [Larp #4426](https://github.com/larpcity/larp/pull/4426)

| Host | Adapter | Driver |
|---|---|---|
| Radeon | `1002:13c0`, Radeon graphics on Ryzen 9 9955HX, PC RDNA2 `gfx1036` | RADV 26.2.4 |
| NVIDIA | `10de:2d59`, GeForce RTX 5060 Laptop GPU | NVIDIA 620.73.04 |

Both physical adapters were tested with GE-Proton11-16, DXVK `a541938e36e0587` and vkd3d-proton `020fc9441762f67`. The replay checks the D3D12 adapter's LUID, PCI ID and software flag. Each `driver.txt` separately identifies the Vulkan driver directly from the same D3D12 device. `interop_probe.cpp` obtains its physical device from the read-only vkd3d-proton interop interface, then queries the Vulkan driver properties. Win64 GNU builds used rustc 1.100.1. Independent control shaders came from DXC 1.10.2611.19 and passed `dxv`. [vkd3d-proton interop interface](https://github.com/HansKristian-Work/vkd3d-proton/blob/master/include/vkd3d_device_vkd3d_ext.idl) [Vulkan driver properties](https://docs.vulkan.org/refpages/latest/refpages/source/VkPhysicalDeviceDriverProperties.html)

The independent HIP run issues native `image_sample_l` on the same physical Radeon. It measures separate owned 80×1, 40×1 and 20×1 textures with one mip each. The 1,236 inputs agree with exact `floor(roundTiesEven(256*u*w)/256)` when `TRUNC_COORD` is clear, and with `floor(u*w)` when it is set. The companion HIP read and the native instruction with HIP's original sampler descriptor return identical bits. The PC GPU establishes this reference for the fixture. The console's exact grid and the result in the game remain unmeasured here.

Keep genuine Microsoft WARP distinct from the two physical replay runs. The author reported 233 WARP errors when the by-hash shift was disabled at the scoped n.8 revision `ac74f011`. Any host-specific correction needs to preserve that use case. Native Windows AMD, Intel and other Vulkan driver revisions require their own sampling data. [WARP control on the n.8 revision](https://github.com/larpcity/larp/pull/4426#issuecomment-7556463261) [Later Windows CI](https://github.com/larpcity/larp/actions/runs/48340709498/job/148434237280)

## Verify or repeat

Run these commands in this directory to check the inputs and recompute the table with exact fractions decoded from the binary32 coordinate bits.

```sh
sha256sum -c SHA256SUMS
python3 verify.py
```

To repeat the Windows compute replay, use a local Larp clone that has the pinned commits, a new output directory for each source role, and a Windows Rust target. This example uses a Windows GNU cross toolchain and a Wine prefix with vkd3d-proton and DXVK. The `main` role with `controls` captures both translated and independent DXC variants. For `parent`, `merged`, or `center`, select the role in `prepare.py` and pass `guest` to the capture script.

```sh
python3 prepare.py /path/to/larp ./source-main main
mkdir -p controls
for mode in 0 1 2; do
    dxc -T cs_6_6 -E main -DPOINT_PROBE="$mode" -Fo "controls/c$mode.dxil" control.hlsl
    dxv "controls/c$mode.dxil"
done
(
    cd source-main
    cargo +1.100.1 test --locked --target x86_64-pc-windows-gnu -p larp-shader --lib --no-run
)
POINT_REPLAY_WINE=/path/to/wine WINEPREFIX=/path/to/prefix \
    VK_DRIVER_FILES=/path/to/radeon_icd.json \
    bash run-capture.sh /path/to/larp_shader-test.exe ./controls ./repeat-radeon 1002:13c0 controls
```

The standalone driver identification program can be built with the standard Windows D3D12 and DXGI import libraries and the public Vulkan SDK headers. In an equivalent Wine prefix, run the resulting Windows test program with the same ICD selection as the readback.

```sh
x86_64-w64-mingw32-g++ -std=c++20 -O2 -I /path/to/vulkan/include -static \
    interop_probe.cpp -ld3d12 -ldxgi -luuid -o interop_probe.exe
```

The native reference needs an LLVM 21 toolchain, ROCm HIP headers and device bitcode, and a visible gfx1036 with HIP image support. `native/build.sh` accepts `PROBE_HIP_PATH`, `PROBE_DEVICE_LIBS`, `PROBE_CLANG`, `PROBE_LLD`, and `PROBE_OBJDUMP` when they live outside the default paths. A fresh source build reproduced the native TSV byte-for-byte and the same disassembly.

```sh
PROBE_HIP_PATH=/path/to/rocm bash native/build.sh
native/point-host native/point.hsaco > native-replayed.tsv
cmp native-replayed.tsv results/native.tsv
```
