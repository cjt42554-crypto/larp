# PR #4489 on physical wave64

The original fix and both replays passed all six checks on an AMD Radeon device. The latest replay starts from `main` with the #3883 bitcode optimization. All seven DXIL containers and all seven raw readbacks are byte-identical across the three revisions. [PR #4489](https://github.com/larpcity/larp/pull/4489) · [Checks](results/checks.tsv) · [SHA-256 digests](results/hashes.tsv)

| Variant | Commit | Base for replay |
| --- | --- | --- |
| Original | `11f4b76bfd87e1c6b56855521bc1007c8aa5037b` | — |
| Replay | `e250b7da131b9e05656eef812ea573b579d859ef` | `1243a7b09f00129114726d15fea8db49b944b666` |
| Current replay | `a557e21a4f34e14f40a1d75dbaa6e3c96ad8c4b9` | `c63f5980c2b0a03781ec5b8a0fb6079ca1138ec4` |

| Guest instruction | Arithmetic comparisons per rounding mode and revision | Preserved upper halves per rounding mode and revision | RNE mismatches | RTZ mismatches |
| --- | ---: | ---: | ---: | ---: |
| `v_fma_f16` | 211,520 | 211,520 | 0 | 0 |
| `v_fmac_f16` | 211,520 | 211,520 | 0 | 0 |
| `v_pk_fma_f16` | 423,040 | — | 0 | 0 |

Each revision passed **1,692,160 arithmetic comparisons** and **846,080 exact upper-half checks**. These counts repeat 3,305 distinct triples across physical lanes and packed halves. Arithmetic NaNs compare by class. All other arithmetic and preserved upper halves compare bit for bit. NaN payload/sign differences against the canonical oracle account for 240 distinct triples per computed half (15,360 lane results). The frozen reference values for both rounding modes were also checked against Berkeley SoftFloat `f16_mulAdd` at `7ba7965422693f5f45b41378481f25916673d3b1`. [Input triples](fma-cases.txt) · [SoftFloat](https://github.com/ucb-bar/berkeley-softfloat-3/tree/7ba7965422693f5f45b41378481f25916673d3b1)

The DXGI adapter returned by the D3D12 device's LUID was AMD `1002:13c0`, flags `0x0`, RADV RAPHAEL_MENDOCINO on Mesa 26.2.4. The run used GE-Proton11-16, VKD3D-Proton `020fc9441762f67+` and DXVK `a541938e36e0587`. The fixture goes through Larp's GFX10 IR and production DXIL emitter. It uses live `v_mbcnt_lo`/`v_mbcnt_hi`, a 64-thread group and a separate output word per lane. The lane control read back `0..63`. Microsoft DXV and DXC 1.10.2611.19 verified the containers, `WaveSize=64` and the live `WaveGetLaneIndex` intrinsic. RADV showed subgroup size fixed at 64 and both native lane-count instructions for the seven PSOs on each revision. [Driver trace fields](results/radv-wave.tsv) · [Microsoft WaveSize specification](https://microsoft.github.io/DirectX-Specs/d3d/HLSL_SM_6_6_WaveSize.html)

## Reproduce

Use a disposable checkout of the original PR head or either pinned base from the table. After fetching the original commit from the upstream repository, use `git cherry-pick -x 11f4b76bfd87e1c6b56855521bc1007c8aa5037b` on each base. Check the replay tree with `git rev-parse 'HEAD^{tree}'` before adding the fixture. The expected trees are `b874e808ffdfb274fd4fc0b58cf42dc5eb2d45c7` on `1243a7b` and `d30710148a5e02ae1abc86f41363ed24c21ecbba` on `c63f598`. The commit hashes can vary with the committer timestamp.

1. Run `python prepare.py DISPOSABLE_CHECKOUT` from this directory. The fixture and support scripts are GPL-3.0-or-later.
2. In the checkout, set `WAVE64_CASES` to the absolute path of `fma-cases.txt`. Set `WAVE64_OUTPUT` to an absolute readback directory. Run `cargo test --locked -p larp-shader --lib physical_wave64_half_fma -- --ignored --nocapture --test-threads=1` on an AMD D3D12 SM 6.6 device with wave64. Set `WAVE64_PCI_DEVICE` to assert a specific device ID. On Wine, cross-compile the test executable with `--target x86_64-pc-windows-gnu --no-run`, then run it in a D3D12-capable VKD3D-Proton prefix with RADV and `RADV_DEBUG=shaders` to capture the driver trace. Use Windows-visible absolute paths for the environment variables.
3. To emit the seven shaders on CPU, change `WAVE64_OUTPUT` to a separate directory and run the test named `emit_physical_wave64_half_dxil`. It sets the measured host capability of 64 lanes without creating a D3D12 device. Compare the emitted DXIL with the prior replay and with the independently dispatched shaders using `compare_replay.py`. If Microsoft `dxv` or `dxc` is outside `PATH`, use `--dxv` or `--dxc`.

```bash
python3 compare_replay.py runs/replay/readback runs/current-replay/dxil-only \
  --readback runs/current-replay/readback --radv-log runs/current-replay/run.log \
  --results runs/current-replay/checked
```

`verify.py` can check the first two runs using `--runs`, with readbacks under `original/readback` and `replay/readback`. `generate_cases.py` regenerates the frozen cases to stdout. To check the reference data against SoftFloat, build `softfloat_check.c` with the pinned library on a little-endian host and supply the executable to `verify.py --softfloat-checker`.
