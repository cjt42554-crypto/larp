# Streaming reverb on the AVX2 and FMA path in Larp #2264

The original PR and its parent produced finite output throughout streams of 1, 13 and 64 impulse-response partitions. The AVX2/FMA implementation changed 86,292 of 122,880 PCM words on the Ryzen 9 9955HX. The largest difference from the parent was 4.471 × 10⁻⁸. Across all three streams, the largest difference from an independent time-domain double-precision convolution was 5.805 × 10⁻⁸ on the PR, and 5.220 × 10⁻⁸ on the parent. These are bounds on this dataset. [PR #2264](https://github.com/larpcity/larp/pull/2264) · [Exact parent](https://github.com/larpcity/larp/commit/13e71fe84009bd3fe9a8832f9b9776dd4b3195c4) · [Exact PR](https://github.com/larpcity/larp/commit/e902f10e05d751ccb3b4eb511627593b0133a6d7)

| Response partitions | Frames checked | Maximum absolute error vs f64, parent | Maximum absolute error vs f64, PR | Maximum absolute parent/PR difference |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 15,360 | 1.9093 × 10⁻⁸ | 1.8045 × 10⁻⁸ | 1.4902 × 10⁻⁸ |
| 13 | 27,648 | 4.9804 × 10⁻⁸ | 4.4704 × 10⁻⁸ | 4.4704 × 10⁻⁸ |
| 64 | 79,872 | 5.2191 × 10⁻⁸ | 5.8048 × 10⁻⁸ | 4.4704 × 10⁻⁸ |

The fixture creates a valid 1,024-frame mono stream and submits each command through `XDspSubmitCommand`. It includes impulses at block boundaries, alternating inputs, a reproducible wide-band input, five gain-ramp shapes and a silent tail long enough to flush the ring. Per-partition real impulse taps are constructed with zero Nyquist energy so that the HLE's discarded Nyquist bin is consistent with the independent model. The direct reference does circular convolution in float64, keeps the second half, applies the documented HLE inverse gain `2/N`, the partition delay and the command gain. The production FFT and complex MACs are excluded from that reference. Both returned tickets and the final silent tail are checked. [Fixture](stream_reference.rs) · [Per-stream errors and PCM hashes](results/streams.tsv)

The exact PR and parent were each run in the real `larp-hle` crate on native Windows/MSVC. All six Windows output SHA-256s matched the corresponding physical Linux-run hashes. On the same QEMU 10.2.1 CPU model, disabling AVX2 alone or FMA alone gave a byte-identical parent and PR across all 122,880 frames in each configuration. Enabling both reproduced the physical Linux bit differences. Separately, applying the PR diff to main `0b599c1e` produced the exact same `convolution.rs` blob `2c7af574997bf948849d679cafe0ff47f6732c6c`. Both the main baseline and that replay matched their historical counterparts in all three streams in all four CPU configurations. These checks exercise the audio processor without an audio endpoint or game assets. [Paired QEMU controls](results/comparisons.tsv) · [Native Windows comparisons](results/windows-comparisons.tsv) · [Windows job](https://github.com/cjt42554-crypto/larp/actions/runs/48301179551/job/148293575188)

For a separate repeated steady-state stream, the PR reduced median thread CPU time per block at 13 partitions by 19.3% and 23.1% on two physical cores of the Ryzen. At 64 partitions it reduced the time by 28.6% and 30.1%. At one partition both paired P10–P90 ranges included zero. A/A controls and raw per-batch CPU and wall times are included. [Timing fixture, raw pairs and controls](timing/README.md)

## Reproduce the streaming comparison

The portable runner needs Linux x86-64, Python 3.12 or later, Git, Cargo, the Rust version expected by the checkout, and the two historical PR commits. Identify the QEMU user-mode executable to run all three virtual CPU controls. When omitted, the command checks the physical CPU only.

```sh
git -C /path/to/larp fetch origin refs/pull/2264/head
python3 -B run_stream_matrix.py /path/to/larp /path/to/new-results --qemu /path/to/qemu-x86_64
```

The portable harness imports the actual upstream DSP sources. On Windows the recorded workflow tests the native HLE crate directly. Fork verification ref `062645a6` contains the exact Windows harness inputs and run commands. [Windows verification sources](https://github.com/cjt42554-crypto/larp/tree/062645a69d44a2f8f2cd1e65c296a717d7043105/.github/verification/dsp2264)

To check the archived data use `sha256sum -c SHA256SUMS` at this experiment's root. To recalculate the timing table offline, run `python3 -B timing/summarize.py timing/results/primary timing/results/repeat` and compare with `timing/results/summary.tsv`.
