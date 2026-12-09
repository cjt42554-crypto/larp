# PR #4489 on physical AMD wave64

## Paired results

The normal-data synthetic packed-FMA dispatch took **31.51% longer** in a dependency chain and **30.84% longer** with four independent accumulators. These are median ratios over 48 adjacent, alternating-order pairs per workload on the AMD integrated GPU `1002:13c0` (RADV RAPHAEL_MENDOCINO, Mesa 26.2.4, GE-Proton 11-16, VKD3D-Proton `020fc9441762f67+`). The measurements cover these compute dispatches. [PR #4489](https://github.com/larpcity/larp/pull/4489)

| Packed FMA workload | Baseline median | Candidate median | Median paired change | Paired p10–p90 | DXIL bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| One dependent accumulator | 279.56 µs | 367.62 µs | +31.51% | +31.45% to +31.55% | 20,984 → 25,640 |
| Four independent accumulators | 280.20 µs | 366.64 µs | +30.84% | +30.80% to +30.87% | 21,008 → 25,660 |

The GPU-timed comparison used `1243a7b09f00129114726d15fea8db49b944b666` and `e250b7da131b9e05656eef812ea573b579d859ef`. The latter has the same stable patch ID as author head `11f4b76bfd87e1c6b56855521bc1007c8aa5037b`. Separately re-emitting from `c63f5980c2b0a03781ec5b8a0fb6079ca1138ec4` and the later replay `a557e21a4f34e14f40a1d75dbaa6e3c96ad8c4b9` reproduced the guest words, host bindings and DXIL byte-for-byte on both sides. The latest pair therefore selects the same GPU inputs. Its check was CPU-side emission and DXIL validation. [Artifact hashes](results/checksums.txt)

## Measurement and readback

Each timed dispatch runs 512 groups of 64 lanes. The production translator processes a guest program with 32 unrolled `v_pk_fma_f16` instructions per thread and a 16-byte store containing four packed values. The chain updates one accumulator and the independent case rotates among four. The other three values in the chain are retained for an identical store. Eight input patterns perturb each packed half in the low significand bits. The guest program and host bindings match between revisions for each shape.

Physical lane indices from the guest's two `v_mbcnt` instructions remain live in the output address. All four DXIL containers pass Microsoft validation and declare `WaveSize=64` with a wave lane-index operation. Diagnostic runs on the same RADV device show API, minimum and maximum subgroup sizes of 64. Untimed readbacks cleared the buffer to a sentinel and then checked all **32,768 addresses × 4 dwords** per revision and workload against the exact binary16 oracle. A wave32 alias would leave half the addresses at the sentinel. Every guest operand and accumulator result was finite and normal, and both rounding models agree on the workload. [Wave evidence](results/wave-proof.txt)

One command list per workload uses GPU timestamps around each dispatch at 100 MHz. It alternates AB and BA, performs 12 warm-up pairs, and records 48 pairs. Each dispatch uses the same physical device, queue and output buffer. A UAV barrier is recorded after each timestamp interval. Pipeline creation, CPU submission, timestamp resolution and readback fall outside those intervals. The reported p10 and p90 are deciles of the per-pair ratios. [Dependent timestamps](results/dependent.tsv) [Independent timestamps](results/independent.tsv) [Recomputed summary](results/summary.txt)

## Replay

Use Python 3.12+ to export each pin into a fresh directory. This includes the shared timing test and keeps existing checkouts untouched. The commands are relative to this evidence folder.

```bash
for variant in baseline patch latest-baseline latest-patch; do
    python3 prepare.py /path/to/local/larp "$variant" "/path/to/scratch/src-$variant"
done
python3 expected.py . oracle
python3 summarize.py results
```

The script expects the replay commits in the local Git object store. The same sources can be reconstructed by cherry-picking author head `11f4b76bfd87e1c6b56855521bc1007c8aa5037b` onto each matching base in separate scratch copies. To stage the fixture in such a copy, place `wave64_timing.rs` under `crates/larp-shader/src/emit/buffer_tests/gpu/` and declare `mod wave64_timing;` inside the `gpu` module of `buffer_tests.rs`.

In each staged checkout, use the normal Larp toolchain and a distinct Cargo target directory. Set `HALF_TIMING_OUTPUT` to a separate directory for that revision and run `cargo test --locked -p larp-shader --lib emit_wave64_timing -- --ignored --nocapture --test-threads=1`. On Linux, cross-build the same tests with `--target x86_64-pc-windows-gnu --no-run` and pass the test name and trailing flags directly to the resulting Windows test executable under Wine. This test only emits files on the CPU.

Set `HALF_TIMING_BASE`, `HALF_TIMING_PATCH` and `HALF_TIMING_EXPECTED` to the baseline emission directory, candidate emission directory, and generated `oracle` directory, respectively. Set `HALF_TIMING_OUTPUT` to a new run directory, `HALF_TIMING_GROUPS=512`, and `HALF_TIMING_FIRST=0`. In the matching baseline checkout, run `cargo test --locked -p larp-shader --lib time_wave64_pairs -- --ignored --nocapture --test-threads=1`, or run that test in the Windows GNU executable under the DXVK/VKD3D-Proton prefix with the RADV ICD selected. The timed fixture checks the physical device ID `1002:13c0`, writes tab-separated raw timestamp ticks, and retains full readbacks locally.
