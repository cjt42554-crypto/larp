I checked the expanded GFX10 regression matrix with `MODE.FP_DENORM[5:4]=0` explicitly written in each shader. The native AMD reference has the same FP32 input/output flush mode for both IEEE states. The 149 direct triples have no subnormal inputs and cover signed zeros, both finite signs, infinities, and positive/negative sNaNs in all three positions. Two NaN results compare as the same class. All other results compare by their exact binary32 bits.

| Physical D3D12 adapter | Guest wave | IEEE clear, `9e67deae` → `7eeb875d` | IEEE set, `9e67deae` → `7eeb875d` |
| --- | ---: | ---: | ---: |
| AMD `1002:13c0` | 32 | 149/149 → 149/149 | 121/149 → 149/149 |
| AMD `1002:13c0` | 64 | 149/149 → 149/149 | 121/149 → 149/149 |
| NVIDIA `10de:2d59` | 32 | 149/149 → 149/149 | 121/149 → 149/149 |
| NVIDIA `10de:2d59` | 64 | 149/149 → 149/149 | 121/149 → 149/149 |

Each baseline IEEE-set row has the same 28 differences, comprising 18 NaN-class changes, four zero signs, four finite signs, and two infinity signs. Separate `(-0,+0)` constant-bound cases still have 20 AMD zero-sign differences with IEEE clear and 16 with IEEE set per wave. All are byte-identical to the base outputs. NVIDIA matches all 32 of those cases with both settings after the change.

Native gfx1036 also agrees with all nine expectations in the compact in-tree class test. FP_DENORM32 was cleared before IEEE was written. The native capture observed both wave widths through all 64 lane indices and recorded MODE `0x000000c0`/`0x000002c0`. Both expected IEEE-on NaNs returned `0x7fc12345` on this hardware.

For these static programs, all 36 paired `d2a832c2`/`7eeb875d` DXIL containers are byte-identical across both guest widths and vendor profiles, including the untouched IEEE controls. All 108 containers across the three revisions pass Microsoft DXV. [Base](https://github.com/larpcity/larp/commit/9e67deae61b30935407fdf248085f8a98af71c78) · [Static revision](https://github.com/cjt42554-crypto/larp/commit/d2a832c2823b5bc3e89e78c1a4511b95309e3ef5) · [Integrated revision](https://github.com/cjt42554-crypto/larp/commit/7eeb875d98486c0b72f6d4e9672e6ebfa3fcf280)
