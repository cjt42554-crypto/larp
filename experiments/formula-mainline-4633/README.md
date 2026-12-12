# Mainline and PR #4633 formula replacement comparison

All 210 round-safe dispatch readbacks matched across the two arms,
comprising 3,348,360 workspace and output words. Across 3,072 accepted GPU timestamp
pairs, Radeon showed higher dispatch times for the PR on the four synthetic
shapes. The extra ordering in the PR also preserved the expected values in a
separate probe that requires all lanes to read a slot before any lane writes
it. Mainline differed in three repetitions of that probe on Radeon.
[Readback totals](evidence/readback-totals.tsv) · [Timings](evidence/timing-summary.tsv)

## Exact inputs

The two shaders are `0aa7934094794dbf.compute.hlsl` at mainline
`bcb9c89bf91f706fb1e7e35c70c6bd6b1c8559de` and PR #4633
`7e1d96cdc2730726d36e0b8fe446b0eaceb92a73`. The mainline file is
byte-identical to the file introduced by `44b6a8dd4f5fefa45e09b46b59cd9b20d0b4fa31`.
[Mainline source](https://github.com/larpcity/larp/blob/bcb9c89bf91f706fb1e7e35c70c6bd6b1c8559de/shaders/replace/0aa7934094794dbf.compute.hlsl) ·
[PR source](https://github.com/larpcity/larp/blob/7e1d96cdc2730726d36e0b8fe446b0eaceb92a73/shaders/replace/0aa7934094794dbf.compute.hlsl)

Both versions use 1,024 threads per workgroup, eight root dwords at `b0`
and a raw descriptor table at `t252 space1`. They share the same typed UAV
views, stream and operand encoding, and half-precision arithmetic.
`R32G32B32A32_UINT` packed stores and `R32_UINT` scalar accesses address the
same workspace. Both round controls and constants up separately to packed
vectors, initialize all 4,096 private group words and write the same packed
backing range. The PR can reuse each thread's cached seed for its first
backing store. The split-dispatch fixture verifies the group offset and the
raw constant-data lookup at heap slot 606,783 or 1,703,935.

Mainline synchronizes once at the start of each round. The PR computes a
workgroup-wide operation count with an atomic maximum, stages all reads
before the slot writes, and synchronizes again after the writes. For `R`
rounds and `S` total maximum slots across those rounds, that is `R` group
barriers in mainline and `3R + 2S` in the PR. Both heap variants passed
DXV with DXC 1.10. The DXIL LLVM listings have one versus five static
`dx.op.barrier` calls with mode 11 and zero versus one groupshared
`atomicrmw umax` site. Driver dumps contained the submitted DXIL for all
six tested pipelines. [DXIL sizes and hashes](evidence/dxil.tsv) ·
[LLVM counts](evidence/dxil-ir.tsv) · [Submission hashes](evidence/physical-submissions.tsv)

## Readbacks

The round-safe fixtures check the complete serialized stream and reject
cross-lane reads of any destination written by a different lane in that
round, including when their slot numbers differ. The validator also excludes
multiple lanes writing the same destination in a round. Cross-lane
dependencies run through earlier rounds, and same-lane dependencies
follow program order. The four timing shapes cover one and eight
workgroups, inactive lanes, empty rounds and streams that finish at
different rounds. Additional readback cases cover partial seed vectors,
cache and backing-buffer access, split dispatch and the two uniform
early returns. The cache-boundary seed tests dispatch a single group
because both shaders can issue overlapping packed writes with more than
one group when the seed range extends beyond 4,096 words.
[Fixture dependencies and coverage](evidence/fixtures.tsv) ·
[Readback summary](evidence/readback-summary.tsv)

The two diagnostic shapes deliberately require within-round ordering.
`slot-snapshot-g1` expects every lane to read the slot-start values
before any lane writes. `slot-chain-g1` expects a lane to see another
lane's completed write from the previous slot. The snapshot differences
show that mainline can observe a value written during the same slot in
these inputs. In one of the wide-heap witnesses, the returned half word
was `0x3a60`, the original seed for that lane after two successive
negations, while the slot model expected `0xb060`. Whether the guest
generates a graph with these edges is still open.

| Device and heap | Mainline snapshot, initial | Mainline snapshot, eight additional batches | Mainline snapshot, combined | PR snapshot, combined |
| --- | ---: | ---: | ---: | ---: |
| Radeon, 1,000,000 | 0/12 | 1/96 | 1/108 | 0/108 |
| Radeon, 2,097,152 | 2/12 | 0/96 | 2/108 | 0/108 |
| NVIDIA, 1,000,000 | 0/12 | 0/96 | 0/108 | 0/108 |

Each numerator counts dispatches with a readback mismatch. Every
`slot-chain-g1` readback agreed across the same repetitions. The initial
run compared 4,106,376 words across 354 dispatch readbacks. The additional
diagnostics compared 6,064,128 words across 1,152 dispatch readbacks. The
three snapshot differences affected 384 words in total, counting both
workspace and output. [Initial and additional results](evidence/diagnostic-totals.tsv) ·
[Per-batch results](evidence/diagnostic-batches.tsv)

The Radeon configuration used RADV 26.2.4 and the RTX 5060 Laptop used
NVIDIA 620.73.04, both through GE-Proton11-16's vkd3d-proton descriptor-heap
backend. The calibration distinguished round-toward-zero from
round-to-nearest for the two driver configurations. NVIDIA's wide-heap
probe returned `0x80070057` from `CreateDescriptorHeap` before a dispatch,
so the NVIDIA measurements cover the 1,000,000-entry heap.
[Adapter, backend and heap records](evidence/profiles.tsv)

## GPU timestamps

The four round-safe shapes passed readback before each timing run. Each
shape and configuration contributed 128 measured pairs in forward
fixture order and another 128 in reverse fixture order, after warmup. Pair order
alternated mainline/PR and PR/mainline. All 3,072 pairs passed the raw
64-bit timestamp order checks. The measurements include the complete
shader changes, including the seeding rewrite and the atomic count.
[GPU clock checks](evidence/gpu-clock-check.tsv)

| Device and heap | Fixture order | Mainline p50 / p95, µs | PR p50 / p95, µs | Median paired change |
| --- | --- | ---: | ---: | ---: |
| Radeon, 1,000,000 | Forward | 87.260 / 94.516 | 107.560 / 111.212 | +22.629% |
| Radeon, 1,000,000 | Reverse | 78.120 / 79.706 | 99.120 / 102.222 | +26.951% |
| Radeon, 2,097,152 | Forward | 78.940 / 88.384 | 99.740 / 106.252 | +26.292% |
| Radeon, 2,097,152 | Reverse | 79.020 / 98.298 | 100.360 / 118.030 | +26.157% |
| NVIDIA, 1,000,000 | Forward | 21.488 / 35.229 | 21.712 / 35.686 | +0.441% |
| NVIDIA, 1,000,000 | Reverse | 21.344 / 35.189 | 21.904 / 36.398 | +0.703% |

The table shows the long, eight-workgroup fixture. Radeon median paired
changes range from +11.234% to +34.847% across all shapes, heap sizes and
fixture orders. The NVIDIA difference is smaller than the observed paired
spread. Original guest translation, in-title correctness and frame times
remain open. [All shapes and pairing spreads](evidence/timing-summary.tsv)

The predecessor experiment removed one barrier from the PR and left
its per-slot write barrier in place. Its timed shapes excluded same-slot
read/write conflicts. The whole-round audit finds earlier-slot and
later-slot cross-lane pairs in those shapes, so this comparison generates
separate round-safe streams for both exact versions.
Run `python3 -B audit-previous-fixtures.py PREVIOUS_FIXTURE_SOURCE` to
recompute the dependency counts.
[Previous fixture dependency audit](evidence/previous-fixture-dependencies.tsv)

## Replay

Run `bash build.sh REPOSITORY` with the two revisions and the introduction
commit present locally. The build exports the exact public shader sources,
validates both heap variants, builds the standalone D3D12 runner and
generates the synthetic buffers. Set `DXC`, `DXV` and `FORMULA_CXX` when
the Linux shader tools and the 64-bit MinGW C++ compiler are outside
`PATH`. The observed compiler version is recorded in
[dxc-version.txt](evidence/dxc-version.txt).

Set `FORMULA_PREFIX` to an isolated test prefix with DXVK and
vkd3d-proton and `FORMULA_WINE` to the compatible Wine executable.
The launcher clears the desktop display variables. Both configurations here
used a wrapper with `exec xvfb-run -a /path/to/wine "$@"` on a separate
virtual display. Use `FORMULA_ICD` for a different Vulkan ICD manifest. The launcher
selects the tested PCI IDs. To replay a device and heap, run the five
stages with a common capture root.

```bash
export FORMULA_CAPTURE="$PWD/runs/capture"
for stage in probe values diagnostic forward reverse; do
    bash run.sh radeon "$stage" 1000000
done
python3 -B verify.py "$FORMULA_CAPTURE/radeon/1000000" results/radeon-1000000
```

Repeat with `radeon 2097152` and `nvidia 1000000`. The NVIDIA 2,097,152
probe records whether this setup accepts the wider heap. For repeat
diagnostics, set `FORMULA_CAPTURE` to a distinct `runs/repeat-N`
directory and `FORMULA_PROBE` to the first run's calibration directory
for that adapter and heap. Run the `diagnostic` stage again for each supported configuration.
A readback mismatch returns status 2 and leaves the output available to
the verifier. Check the completion marker before counting such a run.
A failed probe has no dispatch readback. Aggregate
the initial run and repeat batches with the following command.

```bash
python3 -B collect.py runs/capture results/aggregate --repeat-root runs
```

The runner also accepts direct Windows paths with
`formula.exe VENDOR DEVICE HEAP_SIZE MAINLINE_DXIL PR_DXIL OUT_DIR MODE FIXTURE...`.
The output directory must already exist. The modes are `probe`, `values`,
`diagnostic` and `time`. The probe takes `shaders/rounding.dxil` as its
first shader and `input-nearest/rounding-g1.bin` as its fixture.

This AI-assisted experiment uses public replacement sources and synthetic
inputs. It contains no title captures, binaries or runtime assets.
