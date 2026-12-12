# Exhaustive XMA2 PCM conversion follow-up

On one AMD Ryzen 9 9955HX logical CPU, all **4,294,967,296 binary32 encodings** matched the signed PCM16 interval oracle for each of `4649-preserve-pcm`, `count-halves`, and `parallel-sign`. The full sweep used default MXCSR controls with nearest-even rounding and ran in approximately 0.85 seconds. The probe first checked 71,303,488 encodings per arm. [Sweep results](exhaustive.tsv) · [Source and extracted function hashes](source-sha256.tsv)

The three AVX2 `pcm_to_i32_avx2` functions are copied as written. A wrapper applies signed `VPACKSSDW` to positive and negative inputs. The independent integer oracle uses the monotone encoding order of nonnegative finite magnitudes. Interval `n` ends just before the exact binary32 encoding of `(2n+1)/65536`, placing the tie in the next magnitude interval. Endpoints are clipped separately for each sign. Both infinity encodings saturate, and all nonzero NaN payloads of either sign map to zero. Every interval is half-open. The final packet checks each valid lane and masks only the lanes outside that interval.

Tail probes cover lengths 1 through 7, including packets whose invalid lanes extend past an actual half boundary. Replacing the signed half bias with `0.5` made the oracle reject input `377fffff` with `1` in place of `0`. Removing the count-halves NaN clear made it reject `7f800001` with `-32768` in place of `0`. These two modified kernels each failed through the same packet comparator used by the sweep. The script also runs short probes for the two mutations in every build. [Mutation results](mutations.tsv)

## Build and run

Use an already installed Rust 2024 compiler on x86-64 Linux with AVX2. The original run used Rust 1.100.1 with LLVM 23.1.5 on CPU 18. `XMA_CPU` requests optional Linux CPU affinity. The timeout for the full sweep defaults to 110 seconds and can be set with `XMA_MAX_TIME`.

```bash
export RUSTC=/path/to/installed/rustc
bash run.sh --embedded probe
bash run.sh --embedded full
```

To check provenance with the three full Rust snapshots, pass their directory in place of `--embedded`. The script writes the regenerated `arms.rs` and its source hash table into its output directory. To reproduce the full-comparator negatives, change the bias in `mod preserve` of an isolated `arms.rs` copy to `0.5`, or replace `_mm256_and_ps(v, ordered)` with `v` in the isolated `mod count_halves` copy. Run the binary's `probe` mode after compiling `exhaustive.rs` with `XMA_GENERATED` pointing to the corresponding modified copy's directory.

## Machine-level MXCSR follow-up

The separate Rust diagnostic adds `parallel-sign` to the earlier assembly replay. It takes the add mask from the ordered `v >= 0` comparison on the original input and uses the same integer shift and signed pack. Both `parallel-sign` and `count-halves` returned zero differences in each of the four MXCSR rounding directions over 262,172 inputs per direction. [MXCSR results](mxcsr.tsv)

```bash
"$RUSTC" --edition 2024 -O rounding-with-parallel.rs -o rounding-with-parallel
./rounding-with-parallel > mxcsr.tsv
```

The alternate-rounding checks switch and restore MXCSR inside the assembly block with exceptions masked and DAZ/FTZ disabled. They measure those machine instructions. The Rust-source functions in the exhaustive sweep ran with default floating-point controls.
