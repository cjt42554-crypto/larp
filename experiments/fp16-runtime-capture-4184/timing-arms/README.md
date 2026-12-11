# Full and Boundary-only TwoSum on one Larp revision

Both arms start at `d5d83e63a85c62970a0ddea78c22e15b499e9d16`. Apply one numerical patch per source tree. Full runs TwoSum for every affected fused-half operation. Boundary-only runs TwoSum when the rounded binary32 sum lies on a binary16 rounding boundary for the active mode. It uses the original provisional sum on the other path. Both arms include the same zone-report patch, which formats the existing GPU timestamp sums for four public compute program identifiers. Both timing builds use ordinary emitted shaders. [Base revision](https://github.com/larpcity/larp/tree/d5d83e63a85c62970a0ddea78c22e15b499e9d16) · [TwoSum PR #4489](https://github.com/larpcity/larp/pull/4489) · [Measurement request #4184](https://github.com/larpcity/larp/issues/4184#issuecomment-7552372329)

| Arm | Numerical patch against the base | Resulting `crates/larp-shader/src/emit/lower.rs` Git blob |
| --- | --- | --- |
| A · Full | [twosum-full.patch](twosum-full.patch) | `f598bb5791b753a8cd94b789c66cf44560103c04` |
| B · Boundary-only | [twosum-boundary.patch](twosum-boundary.patch) | `e545a199fb64c3760263a09eaab94f9fedfabe5e` |

The Full patch uses the production hunks from PR head `11f4b76bfd87e1c6b56855521bc1007c8aa5037b`. Its source lowerer blob is `548145ab25b3b4220eba7b26b19cfb12878bccf0`, also used by the original Boundary-only patch. Boundary-only applies those branch changes on top of the Full implementation before generating its own base-relative patch. The [common display patch](cardzones-display.patch) has SHA-256 `73bdb56a50a89c60668b639691906661a9368234c61c0029cd57b9d6cfc3e5c7`. [Original PR head](https://github.com/larpcity/larp/commit/11f4b76bfd87e1c6b56855521bc1007c8aa5037b) · [Package checksums](SHA256SUMS)

## Prepare two builds

Use a clone containing the pinned commit. The script exports it into the given new directory, checks and applies the zero-context patches, then verifies the lowerer and all three modified or added report files.

```bash
bash /path/to/kit/verify.sh /path/to/larp
mkdir -p /path/to/ab
bash /path/to/kit/prepare-arm.sh /path/to/larp full /path/to/ab/full
bash /path/to/kit/prepare-arm.sh /path/to/larp boundary /path/to/ab/boundary
```

Build each release in a separate Cargo target directory on the same toolchain. For example, in each source checkout set `$env:CARGO_TARGET_DIR = "D:\larp-ab\build\full"` or `"D:\larp-ab\build\boundary"`, then run `cargo build --locked --release -p larp`. Give each executable its own output folder. Both source trees were checked as release applications under Windows GNU/Wine. In a negative control with one shared Cargo target, Cargo reused the previous shader library. The PE files had different SHA-256 digests but the emitted FMA shader was identical. Separate targets produced two distinct FMA shaders. [Release builds and shader fingerprints](../results/release-applications/README.md)

## Measure frame time

Start a new process for each trial and run one arm at a time. Assign each arm its own translation cache root and explicit pipeline cache directory outside the source trees. Use separate data roots with equivalent settings and starting state. Warm each arm's own caches the same way. Repeat the matched scene and input sequence, alternating trial order A/B then B/A. Record both UTC window boundaries and retain a separate `play.log` for each trial.

Set the following in the shell that starts `larp.exe` directly. Change `$arm` to `'boundary'` for the second build. The startup pipeline-cache line reports the effective PSO path. The `config` command shows the cache and data roots.

```powershell
$arm = 'full'
$root = "D:\larp-ab\runtime\$arm"
$env:LARP_CACHE_DIR = "$root\cache"
$env:LARP_PIPELINE_CACHE_DIR = "$root\pipelines"
$env:LARP_DATA_DIR = "$root\data"
$env:LARP_CARD_TIMES = '0'
$env:LARP_FP16_WAVE_CAPTURE = '0'
```

From either pinned source tree, run the upstream frame analyzer on each trial with an inclusive start and exclusive end, both in UTC. It writes a CSV of complete report windows and a JSON summary. Compare the frame-weighted mean interval and the median of the individual window P95 values, keeping their labels when reporting.

```bash
python3 tools/frame-report/frame_report.py play.log "$START_UTC" "$END_UTC" output-stem
```

## Measure the GPU zones

For separate diagnostic trials, set `LARP_CARD_TIMES=1` and keep `LARP_FP16_WAVE_CAPTURE=0` in both arms. The matching zone-report line uses per-queue clocks and existing timestamps. Treat stretches as intervals between timestamps. Record clock and mark coverage alongside the paired results and retain the full-list flags.

Copy the included [queue-report tools](tools/queue-report/) into either arm's `tools/queue-report/` directory. List exact report timestamps and fill in a [paired-window TSV](tools/queue-report/fixtures/cardzones/pairs.tsv) from the matched trials.

```bash
python3 tools/queue-report/cardzones_ab.py windows /path/to/full/play.log
python3 tools/queue-report/cardzones_ab.py windows /path/to/boundary/play.log
python3 tools/queue-report/cardzones_ab.py compare /path/to/full/play.log /path/to/boundary/play.log pairs.tsv
```

## Correctness evidence

The existing enabled integer FMA oracle ran in a disposable copy of each arm through the normal shader emitter. Each arm passed 384 synthetic sets per adapter for `v_fma_f16`, `v_fmac_f16` and packed `v_pk_fma_f16`, with guest wave32 and wave64 and round-to-nearest-even and round-toward-zero. The checks covered 512 half arithmetic outputs and 256 preserved scalar upper halves per arm and adapter. The fixtures preserve half input and output denormals, include cancellation, signed zero and overflow, and compare arithmetic NaNs by quiet class. A second rational implementation agreed with the integer oracle on 88,572 input triples and 177,144 rounding results. [Input words and readbacks](evidence/readback/) · [Rational audit](evidence/cpu-audit.txt)

The readbacks on Radeon `1002:13c0` with RADV 26.2.4 and on GeForce RTX 5060 Laptop `10de:2d59` with NVIDIA 620.73.4 were byte-identical across arms. Both ran via D3D12 with GE-Proton 11-16 and VKD3D-Proton build `020fc9441762f67+`. The offline and physical DXIL containers matched for all 48 matrix entries, and DXV validated both sets. The table hashes the original binary containers. The disassembly files trim trailing whitespace from the compiler's text output. Full emitted no conditional branches in these kernels. Boundary-only emitted one for each scalar kernel and two for each packed kernel. These counts apply to the synthetic shaders. Frame and zone timings are open for the representative A/B. [Container hashes and validator results](evidence/shaders.tsv) · [DXIL disassembly](evidence/dxil/)

Run `bash verify.sh` for source bundle integrity and independent checks of the stored readback words and disassembly. Add a local Larp clone path to verify the base archive and replay both patch combinations and report-parser tests. To repeat the rational audit with an installed host Rust compiler, run `python3 fixture/audit-oracle.py --rustc /path/to/rustc`.

To repeat the Wine readback, prepare `oracle-full` and `oracle-boundary` as separate disposable arm exports under `FP16_ARM_WORK`, then run `python3 fixture/prepare-oracle.py` on each export. Build both with `bash compile-oracle.sh full` and `bash compile-oracle.sh boundary`. The recorded tests used Windows GNU Rust 1.100.1 with `FP16_ARM_RUST_TOOLCHAIN=1.100.1`, `FP16_ARM_RUST_TARGET=x86_64-pc-windows-gnu`, and `RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'`. `FP16_ARM_TARGET_DIR` can point to a shared Cargo build cache used sequentially. This build cache is independent of both arms' runtime caches. With the corresponding test executable, provisioned prefix, ICD and DXC/DXV paths, `bash run-oracle.sh full radeon readback` runs a physical check. Select `emit` for the CPU-only shader emission. The scripts list the prefix, driver, compiler, and validator environment variables at their entry points.
