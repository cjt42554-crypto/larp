# XMA decoder overlap between #2818 and #4649

On native Linux, the actual HLE XMA worker inherited the rounding control
of the thread that first enabled a voice. A second call from a different
rounding mode kept the same decoder thread and its original mode. On the
same pre-quantization sample bits, the current #4649 vector conversion
produced 1,040, 1,008 and 1,018 differing samples out of 4,096 in the
three directed modes. Every difference was 1 LSB and occurred away from
an exact half-step. The earlier review already discusses exact-half-step
rounding under the default mode. [Worker results](evidence/worker-summary.tsv)
· [PR #2818](https://github.com/larpcity/larp/pull/2818)
· [PR #4649](https://github.com/larpcity/larp/pull/4649)

## Merge order and file scope

| Input | Commit |
| --- | --- |
| Pinned main | `145c11692b41ed418526c09f40c88cd2551d57ca` |
| XMA overlap and PCM | `06e452d9de222c1e224c3f56ea218608aed0d3d6` |
| Buffered XMA, SIMD IMDCT and DSP | `f21a0d60205695cc03ee99715e7e8bba13082cec` |

Main and the #2818 base have identical XMA and coefficient source.
Main accepts #2818 cleanly. Adding #4649 to that merge conflicts in
`crates/larp-formats/src/xma.rs` and
`crates/larp-hle/src/modules/dsp/convolution.rs`.

Putting #4649 first preserves main's finite overlap-carry validation
in the automatically merged XMA source. The first step conflicts in
convolution, where main already has the AVX2+FMA complex multiply-accumulate
implementation from #2264. Resolving that conflict by retaining main's
convolution and FFT files gives a trial merge that only changes XMA.
Applying #2818 to that trial then conflicts in XMA. Both raw head orders
also report both file conflicts. [Merge receipts](evidence/merge-orders.tsv)
· [#2264](https://github.com/larpcity/larp/pull/2264)
· [#5577](https://github.com/larpcity/larp/pull/5577)

[Buffered reader on #2818](buffered-bits-2818.patch) applies only the
cached 64-bit reader, its decoder call sites, and corresponding test
construction from #4649. It uses one cursor for the cached word and bit
offset and preserves the existing test for non-finite carry. The trial
keeps main's two DSP files byte-for-byte. It also retains #2818's overlap
and PCM kernels and the scalar IMDCT. The more extensive #4649 transform,
temporary-buffer and DSP work can be measured separately against #2264.

[PCM conversion on #4649](pcm-rounding-4649.patch) is the alternative
one-file patch if that series is the integration base. The existing
AVX2 append loops call the #2818 quantizer for both channel layouts.
The patch keeps #4649's reader, subframe, IMDCT, window overlap and DSP files. A later
merge with current main still needs to resolve DSP and retain #5577.
These patches are alternatives on different commits. Cache impact is
NONE for either one. AI-assisted experimental implementation and review.

## Native Linux observation

Ryzen 9 9955HX, Rust 1.100.1, generic x86-64 release build. Tests use the
repository's standalone HLE audio harness. The fixture puts two authored
546-bit frames in each of two independent voice contexts. It sends
`ENABLE_XMA` through `xma_command`, letting the normal
`wake_decoder` initializer start the worker and the production
`pump`, packet reader, decoder and writer fill the APU ring. The
instrumentation in disposable source copies records MXCSR and verifies
the decoded PCM against the ring after both voices drain.

| First caller RC | Worker RC in Linux | #4649 differences / 4,096 | Other four arms |
| --- | --- | ---: | ---: |
| Nearest | Nearest | 0 | 0 |
| Down | Down | 1,040 | 0 |
| Up | Up | 1,008 | 0 |
| Toward zero | Toward zero | 1,018 | 0 |

The independent reference reads each captured binary32 sample, scales by
32768 exactly in binary64, rounds to the nearest integer with halfway
values away from zero, and clamps to the i16 range. The two voices give
identical float and PCM values within each process. The five arms all
agree on the pre-PCM float words within each mode. The candidate that
keeps #4649's IMDCT and reader while transplanting #2818's full overlap
and PCM paths restores every measured lane. The smallest PCM-only patch
also passes the native formats tests and the standard Windows GNU fixture under Wine. [Comparisons](evidence/worker-comparison.tsv)
· [Individual values](evidence/worker-witnesses.tsv)

For example, the scaled value `−0.0179706420749` in the downward mode
was converted to `−1` by #4649, against expected `0`. The default-mode
authored frame contained no ties. These directed modes are machine-level diagnostics. The
[independent conversion test](rounding/README.md) covers exact ties and explains
the default floating-point environment assumed by Rust. Results cover this Linux worker build
and fixture. Native Windows, the real launcher's calling code and whole-title
audio effects require separate evidence. A tolerance or coincidence for
one mode does not establish a guarantee over the whole input space.

The buffered reader passed 90 native formats tests with seven ignored
and matched an independent MSB-first oracle for 231,000 operations across
offsets, truncated byte slices, zero and maximum widths, peeks, reads,
consumption, and skips. Ignoring cache maintenance during a skip caused
the observer to fail as expected. [Native test totals](evidence/native-formats.tsv)

## Windows GNU under GE-Proton11-16

This separate run used the Windows GNU standalone harness compiled
with MinGW, the same 546-bit fixture and the real Windows-configured HLE
worker. All 16 processes completed with worker RC set to nearest,
including all four caller settings. Each process verified 4,096 decoded
PCM lanes in the ring. The four arms gave the same pre-PCM and PCM words
across all four caller settings on this fixture. The experimental
`4649-preserve-pcm` Windows arm replaces only the vector PCM conversion.
It retains #4649's window overlap and IMDCT exactly. The native Linux
`4649-exact-pcm` arm is the separate experiment that also swaps the
overlap kernel.

The observed reset applies to this GE-Proton build and the tested spawn
path. This standard fixture contained no exact half-step. The
[dedicated midpoint case](README.md) exercises one inside a decoded frame. [Wine readbacks](evidence/wine-standard/worker-summary.tsv)
· [Process and executable identities](evidence/wine-standard/test-processes.tsv)

## Reproduce

The local Git clone must contain all three revisions and their history.
The build uses an installed Rust 1.100.1 toolchain and cached dependencies
from the pinned workspace for the native audio harness. It creates
isolated source trees and places instrumentation only in those copies.
Use a compatible x86-64 AVX2 host for the decode observation.

```bash
export LARP_REPO=/path/to/larp
python3 -B split-source.py "$LARP_REPO" source
bash check-merge-orders.sh "$LARP_REPO" merge-check
bash build-format-tests.sh "$LARP_REPO" native-check
bash worker-matrix.sh "$LARP_REPO" stereo-frame-valid.hex worker-check
python3 -B measure-worker.py worker-check measurements
```

The production diffs include no instrumentation. The sixth, optional
source arm `4649-preserve-pcm` applies only the PCM patch. Append that
arm name to the `worker-matrix.sh` command if replaying it separately
in the same output directory. Select available arms with
`measure-worker.py --arms`.

The Windows GNU builder adapts the scratch standalone audio harness to
link the Windows APIs used by the production worker and heap path. Put
your MinGW compiler and dlltool on PATH, set
`CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER` to the x64 linker, and use a
Windows GNU Rust target.

```bash
bash build-windows-worker.sh "$LARP_REPO" stereo-frame-valid.hex windows-build \
    145c1169 06e452d9 f21a0d60 4649-preserve-pcm
export XMA_WINEPREFIX=/path/to/isolated/prefix
export XMA_WINE=/path/to/wine
bash run-windows-worker.sh windows-build windows-capture
python3 -B measure-worker.py windows-capture windows-measurements \
    --expected-rc recorded --arms 145c1169 06e452d9 f21a0d60 4649-preserve-pcm
python3 -B audit-processes.py windows-capture windows-measurements/test-processes.tsv
```

The Windows harness records the worker's observed RC. The verifier
uses that value when evaluating each conversion. Add `--require-nearest` to the
process audit to check the identical GE-Proton outcomes recorded here. The executables were
cross-compiled with Rust 1.100.1 and a MinGW x64 toolchain.
[Executable hashes](evidence/windows-gnu-executables.sha256)
