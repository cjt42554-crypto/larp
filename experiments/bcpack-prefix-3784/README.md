# BCPack trailing bytes in #3784

This replay compares the PR at `6b17f56a7543fe8ccda2e81741f2aaf2c234d3bc` with its mainline parent, `3c5225dc3d700eaf8676961a5338e5af30123dfe`. The BCPack decoder and table files also match main at `e59310e272f0701ca7c26a5eef8dfa144844bf9e`. The reference output is checked against 1,027 public synthetic fixture rows with hashes from GDK `BCPackDecompress`. Each of BC1, BC3, BC4, BC5, BC6H, and BC7 covers 1, 2, 17, 32, 64, 255, 256, 257, and 1,024 blocks. [PR](https://github.com/larpcity/larp/pull/3784) · [Fixture source](https://git.gtahub.st/TrustNo1/Darner/src/commit/35006bc3fe3f91c875658a7f5ac97fb285a7b844/crates/darner-formats/src/bcpack_goldens)

The diagnostic decoder identifies the length consumed for each original stream. Its bytes are checked against the fixture's GDK hash. The test then feeds the original input, its consumed prefix with four different tails, and three true truncations to each Larp wrapper. Before each call, the destination receives a known byte pattern. A successful decode must reproduce the reference bytes exactly. On error the test compares the entire destination to its initial pattern. The same matrix runs on the host CPU with the required AVX2 features and under QEMU with AVX2 disabled. The counts below are per CPU configuration.

| Input | Rows | PR head | Candidate |
| --- | ---: | --- | --- |
| Original or 8 zero bytes | 2,054 | All match GDK | All match GDK |
| One nonzero byte, 31 mixed bytes, or 257 nonzero bytes | 3,081 | All rejected, destination untouched | All match GDK |
| Truncated header, half the stream, or omitted last consumed byte | 3,081 | All rejected, destination untouched | All rejected, destination untouched |

Main reproduced the GDK bytes on 977 unpadded rows. Those same 977 rows also matched with all four tails. On the other 50 BC1/BC4 rows, the PR reproduced the GDK bytes on the unpadded stream and the candidate also reproduced them with each tail. [Counts by format and block count](evidence/matrix.tsv)

## Proposed dependency change

The records fast path in `src/rans.rs` and the general path in `src/format.rs` both enforce zero padding in 0.1.2. [Dependency patch](fast-bcpack-prefix.patch) adds `decode_prefix`, which skips the zero-padding check once lane decoding finishes. It preserves the existing entropy and block checks and uses the same records buffer. The current strict APIs keep their original behavior, including rejection of all 3,081 nonzero tails in each CPU configuration. [Larp wrapper patch](larp-wrapper.patch) selects that API and updates the regression tests. Integration requires an exact pin to a published fast-bcpack version containing the API so that the decoded-result store identity reflects the change.

The full `larp-formats --lib` suite passed on the original and patched trees with 73 passed, 0 failed, and 4 ignored in each. The original dependency was built from the archive matching the PR's Cargo.lock checksum. Both runs used a Cargo path override for that package. The fast-bcpack library tests also passed with 9 passed and 0 failed on each version. These runs cover synthetic fixtures and library tests on Linux. [Test environment](evidence/environment.tsv)

The dependency patch includes a synthetic regression in `tests/decode.rs` using all seven BC modes with the dependency's own generated tables. At 1, 17, 255, 256 and 257 blocks it checks strict rejection, prefix acceptance, and a one-byte truncation with an untouched destination. Substituting the original strict call reproduces the failure. The patched decode test binary passed five tests each on native AVX2 and QEMU without AVX2. [All 56 patched unit and integration tests](evidence/dependency-tests.tsv) passed in the native release build. BC2 remains outside the Larp fixture matrix because Larp does not ship those tables.

## Reproduce

Use an AVX2-capable Linux x86-64 host with Rust, Python 3, QEMU user-mode x86-64, curl, and the standard shell utilities. The script fetches pinned public sources and fixtures, checks their SHA-256, compiles the untouched and patched versions, and records both CPU runs. It accepts a new output directory. Use `RUSTC` and `QEMU_X86_64` to select executables when needed. For an offline rerun, set `BCPACK_TAIL_SOURCE_CACHE` to the previous run's `sources` directory.

```sh
bash reproduce.sh ./bcpack-results
diff -u evidence/matrix.tsv ./bcpack-results/matrix.tsv
(cd bcpack-results/patched/fast-bcpack-0.1.2 && cargo test --release --tests --locked)
```

The BCPack decoder dependency is [fast-bcpack](https://github.com/SergeAx/fast-bcpack) by Sergey Aksenov, based on [bcpack-rs](https://github.com/Ahmet-Dedeler/bcpack-rs) by Ahmet Dedeler. The harness fetches the GPL-3.0-or-later Darner fixture source separately.

AI-assisted implementation and verification.
