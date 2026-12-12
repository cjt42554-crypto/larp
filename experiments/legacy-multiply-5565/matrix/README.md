# Exact-commit signed-zero check for larp #5565

In the [36 recorded runs](readback-summary.tsv) on the physical AMD RADV adapter, the pre-rewrite revision returned `-0` for three cases that require `+0`. The rewrite adds two constant-factor failures. The gated PR head reproduces those two additional failures when the gate is active. All 47 cases pass on the physical NVIDIA adapter on each revision. These results repeated three times with `LARP_HOST_FLOAT` unset and three times with it set to `0` for each revision and adapter. [larpcity/larp #5565](https://github.com/larpcity/larp/pull/5565)

| Revision | AMD RADV actual failures per 47 | AMD RADV with forced wave32 translation | NVIDIA actual failures per 47 |
| --- | ---: | ---: | ---: |
| Pre-rewrite `a87958a5` | 3 | 3 | 0 |
| Rewrite `15fb40ba` | 5 | 3 | 0 |
| Gated head `c49eacc0` | 5 | 3 | 0 |

The three existing AMD failures are signed `-3 × 0`, signed `0 × -3`, and signed `-3 ×` unsigned `0`, with the integers converted to f32 in the shader. The additional two are inline `-2 × +0` and `-0 ×` right-hand inline `+2`. All five failures read back `0x80000000` where the DX9 legacy operation calls for `0x00000000`. Zero multiplied by infinity or NaN returned `+0` in the tested cases, including quiet and signaling NaNs and both zero signs. [AMD RDNA ISA, V_MUL_LEGACY_F32](https://www.amd.com/content/dam/amd/en/documents/radeon-tech-docs/instruction-set-architectures/rdna-shader-instruction-set-architecture.pdf#page=140)

The Radeon device reported `1002:13c0` and wave bounds 32–64. NVIDIA reported `10de:2d59` and wave bounds 32–32. Both ran under Wine with vkd3d-proton `020fc9441762f67+`. The physical runs used the actual runtime vendor and wave capability. On the same Radeon device, forcing AMD Wine off in the head's translator leaves only the three existing failures. The forced profiles change inputs to translation and execute the resulting DXIL on the same physical RADV adapter. The separate DXIL-only profiles do not dispatch. Native Windows AMD execution and the wave width selected per dispatch are outside this measurement.

## DXIL evidence

[Sizes and SHA-256 values](dxil.tsv) cover 72 outputs. Each of the three revisions emitted eight synthetic shaders for each of three profiles. The AMD Wine profile matches byte-for-byte between the rewrite and gated head, and differs in all eight shaders from the pre-rewrite revision. The gated head's AMD without Wine profile matches the pre-rewrite revision byte-for-byte. All eight NVIDIA profile shaders are byte-identical across the three revisions. The profile comparison describes synthetic shaders only.

The head's AMD Wine branch selects operands before `fmul`. In the actual DXIL for `v_mul_legacy_f32_e64` with a right-side literal `+0`, the result is an unguarded `fmul %x, 0.0`. The right-side `-0` form selects between `+0` and `-0` before multiplying. Both adapters still returned `+0` for all 12 literal-right-zero cases in their actual execution profiles. The emitted DXIL therefore merits a portability check for those operands on any further backend that enables the rewrite.

The resolved AMD Wine value also changes all eight head shaders when the modelled wave ceiling remains 64. The [replay across fresh processes](../README.md) checks the corresponding shader-cache and manifest inputs. The head's translated-shader cache hashes wave width, NVIDIA identity and the host-float bits. Its key omits the resolved AMD Wine gate. A shared shader cache can therefore reuse the other translation when the remaining key inputs match. The fixture measures freshly translated shaders and this cache observation comes from source inspection. [Head lowering condition](https://github.com/larpcity/larp/blob/c49eacc0a87ac759b86f16d808bd4a1ff3fd34f7/crates/larp-shader/src/emit/lower.rs#L5565-L5574), [Head shader cache key](https://github.com/larpcity/larp/blob/c49eacc0a87ac759b86f16d808bd4a1ff3fd34f7/crates/larp-gpu/src/shader_cache.rs#L50-L97)

## Reproduce

Export each commit to its own clean directory and apply the corresponding probe patch. Each patch adds one ignored test module to the existing shader tests and uses that revision's production lowering. Build the Windows GNU `larp-shader` library test executable with separate `CARGO_TARGET_DIR` values. The recorded builds used Rust 1.100.1 and MinGW with `-Clink-arg=-static -Clink-arg=-luuid`.

| Commit | Patch |
| --- | --- |
| `a87958a5fd0fc31124b8ff64c27a2f256d385236` | `pre-probe.patch` |
| `15fb40ba38a15a910d5a578352ce405fedd19c44` | `parent-probe.patch` |
| `c49eacc0a87ac759b86f16d808bd4a1ff3fd34f7` | `head-probe.patch` |

```sh
cargo test --locked -p larp-shader --lib --target x86_64-pc-windows-gnu --no-run --message-format=json
```

The Cargo `compiler-artifact` record for test target `larp_shader` gives the executable. Run it with the chosen D3D12 adapter and either an unset or zero `LARP_HOST_FLOAT` value. Under Proton, select the Vulkan ICD explicitly.

```text
larp_shader.exe --test-threads=1 --nocapture --ignored --exact emit::buffer_tests::gpu::host_float_tests::strict_legacy_mul::physical_and_forced_profiles
```

Check for the hardware `DEVICE` receipt, `READBACK` lines, `SUMMARY … checked=47` for each profile and the final `test result:` line. The nonzero exit on RADV reflects the strict bit assertions. `readback-summary.tsv` aggregates the actual and forced readbacks from all 36 test processes.

For DXIL only, set `PR5565_DXIL_DIR` to an existing directory visible to the test process. Run the following test and disassemble the 24 containers per revision with `dxc -dumpbin`.

```text
larp_shader.exe --test-threads=1 --nocapture --ignored --exact emit::buffer_tests::gpu::host_float_tests::strict_legacy_mul::translation_only_profiles
```
