# Integrated XMA and DSP library tests

I exported the unmodified [current-main snapshot](https://github.com/larpcity/larp/commit/869d6b8a650484d2bc2bade5e3d1caccc0dfcc19), the unmodified [#4649 head](https://github.com/larpcity/larp/pull/4649/commits/f21a0d60205695cc03ee99715e7e8bba13082cec), and a separate local integration trial. The Windows GNU tests ran under GE-Proton11-16 Wine and Xvfb. Both PR-containing versions passed 15 DSP tests, including the long IR on decoded XMA. Main passed 14. Each left its DSP benchmark ignored.

| Export | Formats passed / failed / ignored | HLE passed / failed / ignored |
| --- | --- | --- |
| Main `869d6b8a` | 88 / 0 / 6 | 590 / 0 / 9 |
| PR `f21a0d60` | 63 / 0 / 4 | 356 / 1 / 8 |
| Trial on main | 91 / 0 / 6 | 591 / 0 / 9 |

The single failure on the original PR was `xgamesave::crash_tests::a_kept_blob_past_the_link_limit_is_copied`. Its temporary filesystem accepted a link past the test's NTFS limit. Main already has [#5572](https://github.com/larpcity/larp/pull/5572), which returns early on this filesystem. The test framework counts that return as a pass on main and the trial. The NTFS limit itself remains untested here. [Suite receipts](suites.tsv)

## Trial composition

The branch ending at [93332216](https://github.com/cjt42554-crypto/larp/commit/933322164bee3a409a7911078dffcae398bb9440) adds the [scalar-compatible PCM rule](https://github.com/cjt42554-crypto/larp/commit/86471f994acbd0e5bdb2e668bf298663e8b0edc8) and [boundary test](../pcm/evidence/stereo-tail-test.patch) to the PR. Its common ancestor with this main snapshot is `a7c84442d4bd311b4edd44c6224f11aa5c673e06`. The XMA file and FFT table visibility merge cleanly. This retains main's non-finite carry rejection and that test passed. Only `crates/larp-hle/src/modules/dsp/convolution.rs` conflicts. For the trial I took the PR's full convolution file, including its replacement partition tests. This compares the PR implementation with the version already landed in #2264. Their alternative kernels were never stacked in a single hot path. A decision on resolving the upstream conflict still belongs to the maintainers.

The [preparer](prepare.py) checks all three [resulting source hashes](sources.txt). The second export produced by this script was byte-identical to an independent Git merge-tree export with the same one-file choice. The source and profile inputs for the [isolated DSP comparisons](../dsp/README.md) match between `6bf24d1f`, `869d6b8a` and `c04fc84d`.

## Numerical evidence

All six XMA-derived cases emitted the same reported error metrics on the PR and the trial. The 6,000-partition case reached relative peak `3.572e-6`, relative RMS `3.513e-6` and SNR 109.1 dB. These are the PR test's floating-point comparison to its scalar path. The standalone comparison to an independent time-domain reference uses different input waveforms. The [metrics](parity.tsv) have the precision printed by the original test.

## Repeat

Use a repository containing all four pinned Git objects, a new output directory, a configured Rust 1.100.1 Windows GNU target with cached workspace dependencies, MinGW, jq, GNU timeout, Wine and Xvfb. Run from this directory. Select an initialized disposable Wine prefix. Set `XMA_WINE` to an absolute launcher path if needed. The first command only exports files and uses Git's three-way file merge. The checker records the one known filesystem-specific failure when reproduced on the older head. Other failures stop the run.

```bash
python3 -B prepare.py /path/to/larp ./work
export XMA_WINEPREFIX=/path/to/disposable/prefix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
bash check.sh ./work
python3 -B inspect_tests.py ./work > measured.tsv
```

The programs use their own test data. This trial reads no title content or user saves. It supplies integration coverage for the XMA-linked test that the dependency-free benchmark harness omits.
