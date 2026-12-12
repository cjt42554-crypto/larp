# XMA worker readback and integration options

The [#4649](https://github.com/larpcity/larp/pull/4649) description already allows a one-unit PCM difference at half steps. A small, valid stereo frame puts one such sample in the APU output ring. At `f21a0d60` the first frame's zero-based interleaved lane 651 holds **640**. The scalar reference, [#2818](https://github.com/larpcity/larp/pull/2818) at `06e452d9`, and the [PCM-only integration with regression tests](https://github.com/cjt42554-crypto/larp/commit/86471f994acbd0e5bdb2e668bf298663e8b0edc8) produce **641**. The converters receive the same binary32 word `3ca02000`, or exactly 640.5 after scaling. The one-unit difference is a reproducible numerical result. Audibility and gameplay timing remain unmeasured.

## What reached the output ring

The [test encoder scan](find-tie.rs) generates the 62 step values from −31 through 30 and compares two consecutive frames against a second decoder before the overlap history is shifted. It found [five differing halfway values](evidence/half-step-examples.txt). The [step −2 input](stereo-midpoint.hex) is 546 bits in 69 bytes. It contains no recorded audio.

The worker test starts two voice contexts, each with two frames. It verifies distinct caller and decoder thread identities, checks the reported worker rounding direction, and reads the allocated APU rings under their slot locks after the voices drain. Each process compares 4,096 signed samples with the decoder output. A separate [integer oracle](check-midpoint.py) decodes the exponent and mantissa directly and rounds to nearest with ties away from zero. All arms use identical pre-PCM words on the default-mode midpoint input.

| Run | Observed result |
| --- | --- |
| [Windows GNU, full larp-hle test binary](evidence/hle-midpoint/processes.tsv) | Eight XMA source variants × four first-caller rounding settings. All 32 workers used nearest. Only the unmodified #4649 XMA file differed, at the same first-frame sample once per voice in each of its four processes. |
| [Standalone Windows GNU harness](evidence/wine-midpoint/worker-comparison.tsv) | Each of the 16 common captures was byte-identical to its full-crate counterpart. Both Windows GNU runs used GE-Proton11-16. |
| [Linux standalone harness](evidence/linux-midpoint/worker-summary.tsv) | Under nearest, only #4649 differed, twice in 4,096 samples. Directed caller modes propagated to the worker in this build. Under down, up and toward zero the #4649 differences were 968, 1,082 and 956 respectively. The pre-PCM samples can differ between modes. The comparisons hold that mode fixed. |
| [Standard fixture and merge orders](WORKER.md) | Independent standard-frame runs cover Linux and Windows GNU. Source integration checks preserve the finite-carry guard from [#5577](https://github.com/larpcity/larp/pull/5577) and main's DSP from [#2264](https://github.com/larpcity/larp/pull/2264). |

The full-crate run substitutes only the indicated XMA source plus test observation in a pinned `145c1169` checkout. This isolates the XMA path from the DSP conflict. Neither Windows GNU run is a native Windows or hosted CI result. The directed-mode observations are diagnostics of these binaries. Rust source assumes the default floating-point environment.

## Integration options

| Starting point | File | Effect |
| --- | --- | --- |
| #4649 | [Regression tests only](pcm-regression.patch) | Fails two cases on AVX2. One is the decoded 640.5 sample. The other deliberately injects a NaN into a converter test. No NaN was observed in the authored frame. |
| #4649 | [PCM conversion plus tests](pcm-exact.patch) | Reuses arismoko's #2818 quantizer for shreezzz's append loops. Keeps the bit reader, IMDCT, overlap and scalar tails. [Converter-only diff](pcm-rounding-4649.patch) omits the tests. |
| #2818 | [Buffered reader only](buffered-bits-2818.patch) | Transfers the cached bit reader and its call sites. Keeps the scalar IMDCT and #2818 conversion. |
| Main `145c1169` | [XMA-only trial](combined-on-main.patch) | Integrates #4649's XMA file with the carry check and PCM tests. Leaves both main DSP files intact. |
| #4649 with the PCM-plus-tests diff, or original #2818 | [Signed half steps on #4649](signed-4649.patch) · [on #2818](signed-2818.patch) | Alternative that counts signed half steps before packing. It avoids the rounded floating-point addition and its sensitivity to direction. |

Use the patches on their stated bases. The [format suite table](evidence/formats.tsv) includes both AVX2 platforms, the expected negative controls, and a QEMU 10.2.1 scalar control with AVX2 disabled. The test-only patch passed both focused checks in the scalar control. The [earlier native table](evidence/native-formats.tsv) uses one common formats test tree with different XMA files, which accounts for different totals.

## Numeric and performance checks

- [Every binary32 encoding](full-range/README.md) was tested under default rounding for the #2818-derived converter and two integer alternatives. All three packed outputs match the independent interval reference for all 4,294,967,296 input bit patterns, including both signs, NaN payloads and infinities. Two deliberate errors failed the comparator.
- [Directional modes](rounding/README.md) are a separate machine-code check. In 262,172 cases per mode, the floating bias missed exact ties under directed modes. Both integer variants had zero errors in that [instruction-level replay](full-range/mxcsr.tsv). The signed pack saturates +32768 to +32767.
- [Five-arm benchmark and audit](timing/TIMING-AUDIT.md) on a Ryzen 9 9955HX. The buffered reader alone lowered median CPU per decoded frame by 4.80% to 8.28% across 28 non-silent configurations. The PCM-only conversion cost 0.43% to 2.21% versus #4649 in the same runs. In each run, #4649 differed in 20 of 29,824,000 captured words, each by one. All other arms matched. The count includes repeated voices and both ring depths.
- [Code layout and half-step comparison](halves/README.md) adds shared-executable controls. The alternative signed conversion has comparable throughput to the floating-bias conversion. Layout affects the measured cost. The stronger motivation for the alternative is numerical behavior.

All fixtures are synthetic. These local tests omit sound-device output, game data, and end-to-end frame times. The benchmark measures synchronous `Xma::pump` work. The worker observations above exercise asynchronous decoder threads separately. No shader or pipeline sources change. Cache impact NONE. AI-assisted integration, measurement and review.

## Replay

Start from the extracted package outside any working Git checkout. The repository must contain all three full revisions listed in [WORKER.md](WORKER.md). Use Rust 1.100.1, a native Linux AVX2 host, Git, Python 3, Bash, jq and ripgrep. The audio harness builders expect cached Cargo dependencies. For the Windows GNU tests use the matching Rust target, MinGW x64 and dlltool, Xvfb, and a disposable preconfigured Wine prefix. For the full HLE test provide the normal dependencies of the pinned Larp workspace. Keep all generated directories outside the source clone.

```bash
export LARP_REPO=/path/to/larp
sha256sum -c --quiet SHA256SUMS
python3 -B find-tie.py "$LARP_REPO" scan
cmp scan/step--2.hex stereo-midpoint.hex
python3 -B split-source.py "$LARP_REPO" source
python3 -B halves/make-arms.py source
RUSTC="$(rustup which rustc)" bash full-range/run.sh source full
cmp full-range/out/source-sha256.tsv full-range/source-sha256.tsv
python3 -B timing/audit_xma_timing.py timing --out checked
python3 -B halves/verify.py halves checked-halves.tsv
cmp checked-halves.tsv halves/summary.tsv
```

The formats script runs native tests by default. Set `QEMU_X86_64` for the scalar checks. Set `XMA_WINE`, `XMA_WINEPREFIX` and the MinGW linker for Windows. The optional Wine commands below use a separate process for each initial rounding setting.

```bash
export XMA_WINE=/path/to/wine
export XMA_WINEPREFIX=/path/to/disposable-prefix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
export CC_x86_64_pc_windows_gnu=x86_64-w64-mingw32-gcc
export CXX_x86_64_pc_windows_gnu=x86_64-w64-mingw32-g++
export AR_x86_64_pc_windows_gnu=x86_64-w64-mingw32-ar
export QEMU_X86_64=qemu-x86_64
bash formats.sh "$LARP_REPO" checked-formats
diff -u evidence/formats.tsv checked-formats/formats.tsv

arms=(145c1169 06e452d9 f21a0d60 4649-preserve-pcm)
bash worker-matrix.sh "$LARP_REPO" stereo-midpoint.hex linux-run "${arms[@]}"
python3 -B measure-worker.py linux-run linux-tables --arms "${arms[@]}"
bash build-windows-worker.sh "$LARP_REPO" stereo-midpoint.hex win-build "${arms[@]}"
xvfb-run -a bash run-windows-worker.sh win-build win-run
python3 -B measure-worker.py win-run win-tables --expected-rc recorded --arms "${arms[@]}"
bash hle-matrix.sh "$LARP_REPO" full-run stereo-midpoint.hex
python3 -B check-midpoint.py full-run full-tables --standalone win-run
```

The full checker asserts the observed nearest-mode behavior on the reference GE-Proton build. A different platform can use a different thread startup mode. Inspect the recorded worker values if that check fails. Test executable digests identify the recorded runs. Source-equivalent builds can have different binary hashes.
