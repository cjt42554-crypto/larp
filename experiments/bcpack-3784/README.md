# BCPack conformance and warm allocations

The experiment compares four decoder configurations on public synthetic BCPack streams with expected output from GDK `BCPackDecompress`. It also measures heap requests made inside repeated decodes on one thread. It uses a single optimized Linux x86-64 binary containing the pinned decoder sources.

## Reproduce

Use Bash, curl, tar, GNU coreutils, an x86-64 Linux Rust compiler, and QEMU user mode. The recorded run used Rust 1.99.1 and QEMU 10.2.1.

```bash
bash reproduce.sh bcpack-results
```

Set `RUSTC` or `QEMU_X86_64` to an absolute executable path if a tool is outside `PATH`. The script downloads public sources to a temporary directory, verifies `sources.sha256`, and deletes that directory on exit. The result directory contains only TSV files. The GDK oracle is represented by the published expected values. The harness has no dependency on a game installation, an SDK installation, or a GPU.

It runs the binary natively, under `qemu-x86_64 -cpu max,avx2=on`, and under `qemu-x86_64 -cpu max,avx2=off`. Both guest runs assert the same detected BMI1, POPCNT and LZCNT support. The native run reports the host's own four feature flags. The controlled comparison is between the two x86-64 guests on the same QEMU CPU model. The native CPU and QEMU's virtual CPU may expose different unrelated features.

## Source and oracle

| Configuration | Exact source |
| --- | --- |
| Larp main | [`1243a7b09f00129114726d15fea8db49b944b666`](https://github.com/larpcity/larp/tree/1243a7b09f00129114726d15fea8db49b944b666) |
| Larp #1859 | [`1337c66e2f4d2076d73fd3a7ef5f04297f550e5b`](https://github.com/larpcity/larp/pull/1859/commits/1337c66e2f4d2076d73fd3a7ef5f04297f550e5b) |
| Larp #3784 | [`6fc8cef33cad8ab008591ba67d722c42e1117040`](https://github.com/larpcity/larp/pull/3784/commits/6fc8cef33cad8ab008591ba67d722c42e1117040) with [`fast-bcpack 0.1.2`](https://crates.io/crates/fast-bcpack/0.1.2) |
| Combined experiment | The same crate and Larp table file, plus #1859's BC2 rank and dictionary passed to the crate's `Tables::with_bc2` |

- The public Darner fixture at `35006bc3fe3f91c875658a7f5ac97fb285a7b844` supplies 1,076 synthetic inputs. The generated files store lengths and 64-bit FNV-1a hashes of GDK output. Darner reports 950 independently encoded streams and 126 GDK roundtrips of authored BC blocks. There are 1,062 distinct combinations of format, compressed bytes and output length. Darner publishes the generated fixture under its GPL-3.0-or-later project license. [Fixture provenance](https://git.gtahub.st/TrustNo1/Darner/src/commit/35006bc3fe3f91c875658a7f5ac97fb285a7b844/docs/bcpack.md) · [Generated fixture](https://git.gtahub.st/TrustNo1/Darner/src/commit/35006bc3fe3f91c875658a7f5ac97fb285a7b844/crates/darner-formats/src/bcpack_goldens) · [Darner license](https://git.gtahub.st/TrustNo1/Darner/src/commit/35006bc3fe3f91c875658a7f5ac97fb285a7b844/LICENSE)
- Larp #1859 supplies ten additional exact-byte assertions using its small GDK fixture. Some inputs also appear in the Darner corpus. Larp uses GPL-3.0-or-later. The BC2 constant source separately carries an MIT notice. [Larp fixture](https://github.com/larpcity/larp/blob/1337c66e2f4d2076d73fd3a7ef5f04297f550e5b/crates/larp-formats/tests/fixtures/bcpack.txt) · [Larp package license](https://github.com/larpcity/larp/blob/1337c66e2f4d2076d73fd3a7ef5f04297f550e5b/Cargo.toml#L5-L10) · [BC2 notices](https://github.com/larpcity/larp/blob/1337c66e2f4d2076d73fd3a7ef5f04297f550e5b/crates/larp-formats/BCPACK-NOTICES.md)
- The crates.io archive hash matches the `Cargo.lock` entry in #3784. The archive identifies source commit `757502d0d906edd44b99d27e58c6832d2dde7712`. The crate uses MIT OR Apache-2.0 with the listed third-party notices. [Larp lock file](https://github.com/larpcity/larp/blob/6fc8cef33cad8ab008591ba67d722c42e1117040/Cargo.lock) · [Crate source and notices](https://github.com/SergeAx/fast-bcpack/blob/757502d0d906edd44b99d27e58c6832d2dde7712/THIRD_PARTY_NOTICES.md)

## Correctness

The conformance and byte comparisons gave the same results across all three CPU runs. All accepted hash cases matched the published expected values and every accepted raw-block case matched byte for byte.

| Configuration | GDK hashes | Raw byte cases | Refusals |
| --- | ---: | ---: | --- |
| Main | 977 / 1,076 | 6 / 10 | 25 BC1, 49 BC2, 25 BC4 |
| #1859 | 1,076 / 1,076 | 10 / 10 | 0 |
| #3784 | 1,027 / 1,076 | 8 / 10 | 49 BC2 |
| fast-bcpack with #1859's BC2 tables | 1,076 / 1,076 | 10 / 10 | 0 |

#3784's wrapper leaves out the BC2 table hook. Passing #1859's existing constants via `Tables::with_bc2` sufficed for all 49 BC2 hash cases and both BC2 raw-byte cases. This provides a shared decoder option if BC2 support is desired. The decode cache identity would need to incorporate the BC2 table data. [#3784 wrapper](https://github.com/larpcity/larp/blob/6fc8cef33cad8ab008591ba67d722c42e1117040/crates/larp-formats/src/bcpack.rs#L10-L30) · [#1859 cache identity](https://github.com/larpcity/larp/blob/1337c66e2f4d2076d73fd3a7ef5f04297f550e5b/crates/larp-formats/src/bcpack.rs#L40-L50)

## Allocation scope

The counter wraps Rust's system allocator and counts `alloc`, `alloc_zeroed` and `realloc`. Requested bytes are the sum of requested sizes, using the new size for each `realloc`. Inputs, outputs and tables exist before the measurement. The results describe per-call heap traffic in the decoder. Peak process memory and Windows DirectStorage performance are outside this experiment.

`warm_matches_allocating` counts successful fixture rows whose immediately repeated decode allocated on the same thread. On both AVX2 runs, #3784 had zero allocating repeats out of 1,027 matches. All 1,027 repeats allocated with AVX2 disabled in QEMU. The following 16 KiB output cases use three warmups followed by 12 measured calls per decoder and format. The table shows per-call averages.

| Configuration | BC6H calls / bytes | BC7 calls / bytes |
| --- | ---: | ---: |
| Main or #1859, either path | 1 / 14,848 | 1 / 29,696 |
| #3784, native or QEMU with AVX2 | 0 / 0 | 0 / 0 |
| #3784, QEMU with AVX2 disabled | 3 / 82,112 | 3 / 82,112 |

The no-allocation behavior in #3784 is conditional on the records path succeeding. The path requires AVX2, BMI1, POPCNT and LZCNT. The crate takes the allocating general path if a CPU lacks any required feature or a particular request fails to use the records path. The observed AVX2 fixtures all stayed on the records path. The QEMU scalar run covers deployment without the required feature set at the decoder level. [Feature guard](https://github.com/SergeAx/fast-bcpack/blob/757502d0d906edd44b99d27e58c6832d2dde7712/src/rans/avx2.rs#L28-L34) · [Records dispatch](https://github.com/SergeAx/fast-bcpack/blob/757502d0d906edd44b99d27e58c6832d2dde7712/src/rans.rs#L1159-L1184) · [General path](https://github.com/SergeAx/fast-bcpack/blob/757502d0d906edd44b99d27e58c6832d2dde7712/src/lib.rs#L111-L124)

`results` contains the recorded feature flags, per-format conformance, exact-byte assertions and warm allocation counts. `environment.tsv` records the tool versions.
