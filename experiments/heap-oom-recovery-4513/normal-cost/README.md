# Healthy pooled-heap allocation cost

The healthy hit path was measured through Larp's production `heaps::tiles` and `Tiles::drop` on a Radeon iGPU (`1002:13c0`, RADV 26.2.4) and RTX 5060 Laptop (`10de:2d59`, NVIDIA 580.178.04), each through the same GE-Proton11-16 and VKD3D-Proton `020fc9441762f67+`. The CPU is an AMD Ryzen 9 9955HX. Both Windows GNU release test executables used Rust 1.99.1 and the workspace ThinLTO setting. The Linux driver processes inherited affinity to logical CPU 31. [Issue #4513](https://github.com/larpcity/larp/issues/4513) · [Baseline](https://github.com/larpcity/larp/commit/fa29b64edab86746ee7b1dbbb99984b42e517077) · [Candidate](https://github.com/cjt42554-crypto/larp/commit/bcfdd6225f319fea79d94911047900a781e06d39)

The clearly repeatable change was the **fragmented fit**, which took **0.8–2.5 ns longer** per take and release across the A/B runs. The single-empty-heap fit changed direction between runs and was within about one nanosecond before and after. The candidate successfully reused the exact same COM heap throughout each fit-only run.

## Fit-only comparison

| Physical D3D12 adapter | Fit | Baseline | Candidate | Paired median | Paired p10–p90 |
| --- | --- | ---: | ---: | ---: | ---: |
| AMD RADV | Single empty heap, 64 KiB | 69.538 ns | 69.423 ns | −0.194% | −0.379% to +0.528% |
| AMD RADV | Fragmented heap, 192 KiB | 70.440 ns | 71.836 ns | +1.984% | +1.809% to +2.188% |
| NVIDIA RTX 5060 Laptop | Single empty heap, 64 KiB | 70.905 ns | 70.243 ns | −0.979% | −1.318% to −0.676% |
| NVIDIA RTX 5060 Laptop | Fragmented heap, 192 KiB | 71.085 ns | 72.191 ns | +1.555% | +1.236% to +1.970% |

Each worker starts one physical D3D12 device and allocates one 128 MiB card heap. A timed fit takes a real tile range, releases it, and repeats. In the fragmented test, two 64 KiB pieces stay held and block a 64 KiB hole from coalescing. A 192 KiB request must fit the later region. The test checks native heap identity and expected offsets before and after every timed batch. The benchmark-only counter runs immediately before the real native `CreateHeap` call. Every timed fit batch reported zero calls. Each fit-only worker reported one creation and one live heap when it ended. No resource mappings or command-list submissions occur during the fit or growth tests.

There are four warm-up batches and 32 measured pairs per layout, with 100,000 consecutive operations per variant per batch. Each pair executes sequentially in AB or BA order with equal counts. The two persistent processes avoid device startup in the measurements. An A/A control runs the exact baseline executable in both workers. In the fit-only controls the A/A medians ranged from −0.812% to +0.173%. The initial A/B run, which also sampled new heap creation between some fit batches, yielded fragmented increases of +1.043% on AMD and +3.481% on NVIDIA. Its empty fit changed by +0.112% and +1.341%. Reversing worker startup on AMD produced fragmented +1.584% and empty +0.873%. [Raw paired timers and verification logs](runs/) · [Computed spread](summary.tsv)

The candidate searches and takes a fit before inspecting retry state. Disassembly of the two exact x86-64 test binaries shows that the common `take` function reserves 328 bytes of stack space in the candidate versus 264 in the baseline. The indexed size of a pool grows from 32 to 48 bytes. These are build-specific machine-code observations. The experiment measures both changes together. [Executable hashes and sizes](native-code.tsv)

## Healthy no-fit control

A separate condition drops the sole empty spare outside the timer and requests a valid 64 KiB piece. The actual driver path creates a new 128 MiB heap, returning it to the same pool. The counter confirms exactly one native call per request. The largest simultaneous backing across the two workers is 256 MiB. This exercises the healthy first-growth path without injecting resource failures.

On AMD the second worker in one execution order routinely took 17–19 ms while the other order took tens of microseconds. The same pattern appeared with the exact same baseline binary in both workers, and reversing startup order preserved it. For example, the A/A second worker took a median 17.973 ms on AB pairs and 16.4 µs on BA pairs. The AMD per-pair growth figures characterize the runtime order effect in this harness. On NVIDIA the A/B growth medians were 1.492 ms and 1.463 ms with a paired median of −1.885%, p10–p90 of −13.317% to +7.866%, and an A/A paired median of −0.458%. [All fit and no-fit raw pairs](runs/) · [Summary](summary.tsv)

## Reproduce

Run in a disposable copy of this directory on Linux with Python 3.12 or newer, an x86-64 MinGW toolchain, Rust 1.99.1 and an existing Wine prefix with VKD3D-Proton and DXVK. The checked-in `heaps-candidate.rs` gives the exact candidate blob `ea15e8238e9cfa59934647129c833bc7ccf96b3e`. The setup script archives the pinned baseline, copies that candidate file only into its disposable snapshot and adds the same test instrumentation to both variants. The existing selection expects the two observed GPU identities and uses the corresponding system Vulkan ICD file. The `--icd` option takes a different absolute ICD path for the selected adapter.

```sh
git clone https://github.com/larpcity/larp.git larp
python3 prepare.py larp src-base
python3 prepare.py larp src-candidate
rustup target add --toolchain 1.99.1 x86_64-pc-windows-gnu
bash build.sh base
bash build.sh candidate

wine=/absolute/path/to/wine
prefix=/absolute/path/to/d3d12-prefix
for adapter in radeon nvidia; do
    python3 measure.py "$adapter" --wine "$wine" --prefix "$prefix" \
        --fits-only --output "regenerated/$adapter-fits"
    python3 measure.py "$adapter" --wine "$wine" --prefix "$prefix" \
        --fits-only --second base --output "regenerated/$adapter-fits-aa"
    python3 measure.py "$adapter" --wine "$wine" --prefix "$prefix" \
        --output "regenerated/$adapter"
done
python3 summarize.py regenerated/*/pairs.tsv
sha256sum -c MANIFEST.sha256
```

Omit `--fits-only` to include no-fit growth or add `--reverse-start` to independently reverse worker creation order. The elapsed times are CPU-side latency for this synthetic single-caller workload. Frame time, contention between game threads and Windows-native performance are outside these measurements.
