# FDiv GPU readback

Six independent test processes completed all 45 baseline/candidate pairs. The readback comparison found zero bit differences across 810 float word pairs, including zero NaN payload or encoding differences. All 540 shader-written markers matched. The RADV guest-conformance checks **failed in 3 of 3 runs**. The NVIDIA test passed in 3 of 3 runs. [Run results](gpu-runs.tsv) · [Per-case readbacks](gpu-cases.tsv)

| Device and driver | A/B word differences per run | Guest guard errors per run (baseline / candidate) | libtest |
| --- | ---: | ---: | --- |
| Radeon iGPU reported as AMD Ryzen 9 9955HX, RADV RAPHAEL_MENDOCINO 26.2.4 | 0 | 2 / 2 | FAIL × 3 |
| GeForce RTX 5060 Laptop GPU, NVIDIA 620.73.04 | 0 | 0 / 0 | PASS × 3 |

Both devices used GE-Proton11-16 and D3D12 through vkd3d-proton, build `020fc9441762f67+`. On RADV, the `-255.0` divisor cases `(x=0, y=1)` and `(x=1, y=0)` returned `80000000` (`-0.0`) from the legacy guard in both variants. The expected word is `00000000` (`+0.0`). The test printed all cases and both summaries before failing. The baseline and candidate `negative` containers have the same signed SHA-256 and each contains the guard. [DXIL identities](dxil-identities.tsv)

The baseline is `11391f3a8f03424e47f8746638732ddbe7ab50c2`. The candidate applies [fdiv-opcode-fix.patch](fdiv-opcode-fix.patch), SHA-256 `40143580ad84228c1268c0bc2f64f47f60e43e7d0d1820f6dd800b5f57eebfc3`. DXV accepted all 20 SDiv containers. DXC 1.10 verified single-thread groups, input `t0,space1`, output `u1,space1` and guard counts. Seven baseline/candidate fixture pairs are byte-identical. The `/255` fixture and the two fixtures adjacent to `16.0` each fold one guard.

Each dispatch uploads a nonce-derived input marker with its two data words. The shader XORs it with `4719fafe` and writes the result alongside the three float words. The log verifier recomputes the expected marker from the run's high marker bits and the one-based case number, then checks both fourth readback words independently.

## Reproduce

From this directory with the pinned commit in a local Git repository, use Rust 1.100.1, a Windows GNU target and linker, and DXC/DXV 1.10. The build uses one Cargo job by default.

```bash
export LARP_REPO=/path/to/larp DXC=/path/to/dxc DXV=/path/to/dxv
export RUSTUP_TOOLCHAIN=1.100.1
bash build.sh
```

Set `WINEPREFIX` to an isolated D3D12-enabled Wine/vkd3d-proton prefix and set `WINE_BIN`, `RADV_ICD` and `NVIDIA_ICD` to the Wine executable and the corresponding Vulkan ICD JSON files. Run the same binary in three fresh processes per adapter.

```bash
export WINEDLLOVERRIDES="d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d"
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
test=emit::buffer_tests::gpu::fdiv_gpu::fdiv_legacy_guard_readback_pass2
for gpu in radeon nvidia; do
    case "$gpu" in
        radeon) icd="$RADV_ICD" ;;
        nvidia) icd="$NVIDIA_ICD" ;;
    esac
    for run in 1 2 3; do
        status=0
        VK_DRIVER_FILES="$icd" VKD3D_DEBUG=info \
            "$WINE_BIN" out/fdiv-readback-pass2.exe --ignored --exact "$test" \
            --nocapture --test-threads=1 > "$gpu-fdiv-readback-pass2-$run.log" 2>&1 || status=$?
        printf '%s run %s exit %s\n' "$gpu" "$run" "$status"
    done
done
```

`python3 verify_gpu_logs.py --table runs {radeon,nvidia}-fdiv-readback-pass2-{1,2,3}.log` derives the run TSV from the readback words. Use `--table cases` for the per-case TSV. The verifier returns `1` when the evidence records a guest or A/B failure and `2` for inconsistent or incomplete evidence.
