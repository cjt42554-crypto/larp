# XMA synthetic frame refresh at #2818

ExzoTikStyle's `3c34ea6766d01a0a26b62dc8885d373018df0b37` refresh changes the test module in `xma.rs`. Its production decoder and quantizer are byte-identical to the parent `1252390bd11706b438cdfa082de5df5ddd66d4a0`. The older reviewed #2818 head `06e452d9de222c1e224c3f56ea218608aed0d3d6` also has the same `xma.rs` as that parent. The new code writes a zero pad bit and a clear continuation bit, draws signed random samples in two test helpers, and asserts decode success in the ignored benchmark even in release. [#2818](https://github.com/larpcity/larp/pull/2818)

## Frame lengths and PCM

The declared length includes the 15-bit length field. The consumption column is the reader position immediately after decoding the frame payload.

| #2818 fixture | Previous | Refreshed | Consumed | Second frame in one packet, previous → refreshed |
| --- | ---: | ---: | ---: | ---: |
| Mono | 133 bits / 17 B | 127 bits / 16 B | 125 bits | 165 → 159 |
| Stereo | 232 bits / 29 B | 226 bits / 29 B | 224 bits | 264 → 258 |

The encoded payload after the length field is identical. The old builder left eight trailing zeros, while the new builder declares two. In each decoder, both forms yield identical PCM and overlap carry after two frames, with the same final flush. The standalone probe also places two copies of each fixture in one synthetic XMA packet, sets the first continuation bit, and calls the production `read_frame` and `Decoder::decode` entry points. The refreshed cases exercise a second frame at a non-byte-aligned offset. The upstream trailer test fails as expected on the old builder and passes on the refreshed builder. [Frame evidence](evidence/frames.tsv) · [Test outcomes](evidence/tests.tsv)

The `f21a0d60` DSP long-IR test has a **separate** stereo fixture of 552 bits in 69 bytes. Its decoder consumes 544 bits. Updating its length to 546 bits changes the second byte from decimal 81 to 69, keeps the same storage length, and leaves the encoded payload intact. All four tested decoder variants produce identical 24-frame PCM and carry for both forms, including the 24,576 interleaved words read by the DSP fixture. [Separate DSP fixture probe](evidence/dsp-fixture.tsv) · [Fixture-only patch against #4649](evidence/dsp-fixture-trailer.patch)

## Negative samples

Shifting the LCG state by 33 left a nonnegative 31-bit value before the signed cast. Shifting by 32 exposes the sign bit. These counts are for the actual seed and iteration counts used in the helpers. The hand-written edge cases in the parity test already include negative inputs.

| Stage | Draws | Previous negatives | Refreshed negatives |
| --- | ---: | ---: | ---: |
| Parity overlap input and coefficients | 1,868 | 0 | 962 |
| Parity PCM random inputs before overrides | 1,118 | 0 | 567 |
| Benchmark draws | 1,024 | 0 | 527 |
| Benchmark samples after the real overlap helper | 1,024 | 119 | 531 |

The old overlap step itself can generate negative samples even with positive draws. The refresh broadens both the raw corpus and the values fed to PCM. [Signed sample distributions](evidence/sample-signs.tsv)

## Integration check

For nine identical stereo pairs, the left sample is `f32::from_bits(0x3ca02000)` and the right sample is its negation. Scaling gives exact `+640.5` and `-640.5`. The independent expected result is `(641, -641)` under nearest with ties away from zero.

| Source | First eight pairs | Ninth pair |
| --- | --- | --- |
| #2818 before and after the refresh | `(641, -641)` | `(641, -641)` |
| Original #4649 `f21a0d60` | `(640, -640)` | `(641, -641)` |
| Buffered integration `86471f99` | `(641, -641)` | `(641, -641)` |

The host reported MXCSR `0x1f80`. The original #4649 eight-pair loop uses the nearest-even instruction in that mode. Its scalar remainder uses the scalar tie-away rule. The buffered integration retains #4649's reader and append structure and uses the exact quantizer shared with the updated #2818. Its byte-identical helper was checked directly against the new head. [PCM boundary results](evidence/pcm.tsv) · [#4649 review witness](https://github.com/larpcity/larp/pull/4649#pullrequestreview-6311827897)

The highest-value integration check remains the existing exact nine-pair assertion through the resolved production dispatcher. The refreshed #2818 frames and the separate #4649 DSP frame both decode to the same PCM even on the original #4649 arm with the verified half-step mismatch. The new trailer test already covers the benchmark-frame helper. The two-frame packet probe is additional coverage for successor offsets after trimming. The combined Cargo build and Windows runtime are separate validation steps for the final resolved source.

## Repeat locally

Use an existing Rust 1.100.1 toolchain on x86-64 Linux with AVX2 and a Git repository containing the four pinned revisions. The harness reads pinned XMA modules and tables and runs focused standalone libtests. It also tests the old trailer and buffered PCM failures as negative controls. There is no Cargo dependency resolution, timed benchmark, or audio-device output.

```sh
export RUSTUP_HOME=/absolute/path/to/existing/rustup
export RUSTUP_TOOLCHAIN=1.100.1
taskset -c 19 python3 -B check.py /path/to/local/larp ./reproduced
```

The export includes hashes for all pinned sources and generated PCM and carry. Generated binaries exist only inside temporary directories. [Pinned source provenance](evidence/provenance.json)
