# Quantizer timing with common executable controls

The signed half-step converter is a way to make the vector math independent of directed rounding. The measurements here give no consistent speed advantage over reusing #2818's float conversion.

Each experiment timed the nine scenarios and two output ring depths of the [initial experiment](../timing/TIMING-AUDIT.md) on logical CPUs 11 and 29 of one Ryzen 9 9955HX. The two mono silence scenarios are reported separately. An arm appears at each position four times in 20 blocks for each scenario and ring. A process does one warm-up and six timed passes. Each cell is the median of 20 paired percentage changes. The table reports the median across the 14 non-silent cells per layout and CPU. Positive values mean additional thread CPU time per decoded frame, with the same empty-probe subtraction as the initial experiment.

| Layout | CPU | Signed input mask vs #4649 | Signed input mask vs float bias |
| --- | ---: | ---: | ---: |
| Separate binary per arm | 11 | +0.850% | −0.002% |
| Separate binary per arm | 29 | +0.747% | +0.084% |
| Shared, forward | 11 | +1.639% | +0.030% |
| Shared, forward | 29 | +1.685% | −0.031% |
| Shared, reverse | 11 | +1.396% | +0.330% |
| Shared, reverse | 29 | +1.394% | +0.284% |

[All effects, including silence and wall time](summary.tsv) · [Build hashes](binaries.sha256) · [Forward symbols](forward-symbols.txt) · [Reverse symbols](reverse-symbols.txt)

The separate executable results include compiler and code layout effects. The shared control uses the same #4649 binary for the four conversions of interest. It dispatches once per append call using a table and a relaxed selector set once before the benchmark starts. The two shared builds put the same four bodies in reversed module and table order. The source-selection message is checked on every invocation. Function dispatch and disabled outer inlining affect absolute time. These controls isolate the rest of the decode pipeline within each layout. The main PCM reference is always a separate build.

All six runs give identical PCM receipts per voice and ring across layouts. The only mismatch against the pinned main reference is the original #4649 implementation, at the same 20 signed words per run. The eight-voice mono workload deliberately reuses the same input, so these counts do not estimate frequencies in real audio. Each signed implementation has the same packed output as the float-bias version here.

| Arm | Conversion |
| --- | --- |
| `145c1169` | Reference XMA file |
| `f21a0d60` | #4649 with MXCSR-controlled nearest-even ties in default mode |
| `4649-preserve-pcm` | #4649 with #2818's signed floating-point bias and truncation |
| `count-halves` | Truncate after scaling by 65536. Add one for nonnegative counts and shift right arithmetically. |
| `parallel-sign` | Same counting operation. Compute the add mask directly from an ordered input comparison with zero. Negative values that truncate to zero still map to zero. |

The [full-domain check](../full-range/README.md) verifies the actual packed conversion. The [supplemental instruction test](../full-range/mxcsr.tsv) covers directed modes. The last arm is the one in the two signed patches. The tests do not require any machine-wide change to floating-point settings.

## Replay

Use a native x86-64 Linux AVX2 host with the pinned toolchain, Cargo dependencies, binutils, jq and taskset. Select two available CPUs. This example uses the original logical CPU numbers. The initial benchmark can be rerun separately with the `build.sh` and `compare.py` in [timing](../timing/).

```bash
python3 -B verify.py . checked.tsv
cmp checked.tsv summary.tsv
bash build.sh "$LARP_REPO" build
bash build-bank.sh build
mkdir results
for c in 29 11; do
    python3 -B compare.py "results/cpu-$c" --build build --cpu "$c" --rounds 6 --blocks 20
done
for mode in forward reverse; do
    cpus="29 11"
    if [[ $mode == reverse ]]; then cpus="11 29"; fi
    for c in $cpus; do
        VOICEBENCH_BANK="$mode" python3 -B compare.py "results/$mode-$c" --build build --cpu "$c" --rounds 6 --blocks 20
    done
done
python3 -B verify.py results rerun.tsv
```

For different logical cores, pass their numbers to `verify.py` with `--cpus`. The receipt checker validates the ordering and shapes, recomputes all paired statistics and compares per-voice identities. It cannot reconstruct PCM from a digest or recover individual pass durations from a percentile. Repeat the captures to verify those properties on another build.
