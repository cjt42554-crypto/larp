# Enabled binary16 FMA regression for #4489

The test patch extends the existing `fused_half_multiply_add_rounds_once` unit test in `11f4b76`. It computes binary16 FMA results from an exact scaled `i128` sum using a search for neighbouring encodings. The test exercises 32 distinct triples in each arithmetic half for guest wave32 and wave64. It uses nearest-even and toward-zero, the two FP16 rounding modes Larp currently implements. Arithmetic NaNs must be quiet and may vary in sign and payload. The scalar destination's untouched upper half must match its original 16 bits, including NaN encodings. [Cherry-pickable test commit on the PR head](https://github.com/cjt42554-crypto/larp/commit/22cb6ac50603c16ccf1c6a3a67472ec33e2efe26) · [Test patch](add-exact-reference.patch) · [Original PR](https://github.com/larpcity/larp/pull/4489) · [Review request](https://github.com/larpcity/larp/issues/4184#issuecomment-7552372329)

The fixture preserves FP16 input and output subnormals under the default guest setting. It covers a subnormal separately in each source position with a normal output, and positive and negative subnormal outputs from normal inputs. It also checks signed underflow, exact cancellation and the finite overflow edge. Explicit FP16 flush modes are outside Larp's current implementation. AMD's physical ISA supports those modes and the earlier gfx1036 experiment records their separate input and output behaviour. [Default FLOAT_MODE and rounding tracker](https://github.com/larpcity/larp/blob/9135afc812c1e42a41f1f9ef49b0fd6ad336aa4a/crates/larp-shader/src/emit/lower.rs#L747-L780) · [AMD MODE register specification](https://www.amd.com/content/dam/amd/en/documents/radeon-tech-docs/instruction-set-architectures/rdna2-shader-instruction-set-architecture.pdf#page=23) · [Prior native denormal probe](https://github.com/cjt42554-crypto/larp/tree/49ac47d362e4af34164de16b6040fa6d2601aa9c/experiments/fp16-wave64-4489/guest-isa)

An independent rational model agreed on 91,855 distinct triples and both rounding modes. Those include every encoding in at least one operand, the GPU test cases and the previously published gfx1036 fixture. The audit also matched 26,440 archived native arithmetic words using the preserve-denormal MODE. The corresponding native wave32 and wave64 tables have equal digests. [CPU audit](audit-oracle.py) · [Results](results/oracle.txt) · [Native wave agreement](https://github.com/cjt42554-crypto/larp/blob/49ac47d362e4af34164de16b6040fa6d2601aa9c/experiments/fp16-wave64-4489/guest-isa/wave-agreement.tsv)

## D3D12 results

The new test dispatches 384 cases on each device per passing revision, checking 512 arithmetic halves and 256 untouched scalar halves. It ran through GE-Proton11-16 and VKD3D-Proton `020fc9441762f67+` on Radeon `1002:13c0` with RADV 26.2.4 and an RTX 5060 Laptop with NVIDIA 580.178.4. Duplicate physical passes from `EnumWarpAdapter` in DXVK are excluded. The FMA test uses one-thread groups, which RADV compiled at physical wave32 even for the guest-wave64 programs. The earlier separate #4489 lane-indexed test provides physical wave64 evidence for fused arithmetic. [Revision fingerprints and outcomes](results/runs.tsv) · [RADV subgroup records](results/radv-shaders.tsv) · [Earlier physical wave64 FMA run](https://github.com/larpcity/larp/pull/4489#issuecomment-7548565776)

| Production code under the same test | Radeon | NVIDIA |
| --- | --- | --- |
| FMA PR's parent `9135afc8` | First witness `3e02`, expected `3e01` | Same |
| Fused FMA `11f4b76` | Pass | Pass |
| Conversion-free narrowing `8576b5f` alone | First witness `3e02`, expected `3e01` | Same |
| `8576b5f` with `11f4b76` lowering applied | Pass | Pass |

Microsoft DXV accepted all 11 distinct containers recorded across these and the narrowing runs below. [DXV records](results/dxv.tsv)

## Physical wave64 narrowing at #3825

The unmodified `f16_narrowing_to_nearest_even_matches_its_model_on_the_gpu` test at `8576b5f` passed on the same two GPUs. RADV compiled that one-thread shader at wave32. A separate replay uses the same production narrowing and the test author's exact input generator with one 64-thread group. It sends different signs through even and odd lanes and stores at separate lane addresses. Both the narrowing shader and the lane-control shader used fixed wave64, as confirmed by matching the captured DXIL names to the RADV logs. The control returned IDs 0 through 63. [Exact #3825 commit](https://github.com/larpcity/larp/commit/8576b5f37bd91396c4525a9dea436343b7033424) · [Driver records](results/radv-shaders.tsv) · [Lane control](results/narrowing-wave-ids.tsv)

All 332,032 lane words matched the authored model and an independent rational conversion. The 5,188 dispatches covered 10,356 distinct f32 input words when including both signs. NaN payload bits and signs matched the narrowing contract. The saved table reduces each set of 64 lanes to two parity values per input pair after checking every lane. The auditor reconstructs the original full readback SHA-256. [Readbacks](results/narrowing.tsv) · [Original digest](results/narrowing-raw.sha256) · [Independent checker](audit-narrowing.py)

## Reproduce

Use disposable checkouts and the Rust toolchain pinned in the repo. These GPU tests need a D3D12 adapter reporting at least shader model 6.6. Use separate Cargo target directories when comparing revisions.

On `11f4b76bfd87e1c6b56855521bc1007c8aa5037b` apply `add-exact-reference.patch` with `git apply`. Then run the relevant unit test and CPU audit.

```sh
cargo test --locked -p larp-shader --lib fused_half_multiply_add_rounds_once -- --nocapture --test-threads=1
python3 -B "$package/audit-oracle.py" crates/larp-shader/src/emit/buffer_tests.rs
```

Pass `--native-dir /path/to/published/guest-isa/readbacks` to include the native arithmetic capture in the audit. The patch `baselines/reference-only.patch` creates the expected failing test on `9135afc8`. Use `baselines/reference-with-narrow.patch` for the equivalent check on `8576b5f`. For the combined passing test on that revision, also apply `baselines/only-fused.patch` to its translator.

For the wave64 replay, run `python3 -B "$package/install-wave64.py" /path/to/8576b5f/checkout` and set `WAVE64_OUTPUT` to a new, OS-visible absolute output path. Set `WAVE64_PCI_DEVICE=13c0` to require that AMD device ID. Then run `cargo test --locked -p larp-shader --lib narrowing_runs_at_physical_wave64 -- --nocapture --test-threads=1`. With MinGW and Wine, select RADV and use `RADV_DEBUG=shaders` to capture subgroup sizes. The dispatch code reuses the earlier #4489 synthetic lane-indexed probe. [Replay source](narrow_wave64.rs) · [Earlier harness](https://github.com/cjt42554-crypto/larp/tree/49ac47d362e4af34164de16b6040fa6d2601aa9c/experiments/fp16-wave64-4489/larp-wave64)

From this package, verify file digests and run the offline narrowing audit.

```sh
sha256sum -c SHA256SUMS
python3 -B audit-narrowing.py results/narrowing.tsv "$(cat results/narrowing-raw.sha256)"
```
