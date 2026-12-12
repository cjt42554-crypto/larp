# BCPack tail follow-up at a3a47144

[SergeAx's dependency update](https://github.com/larpcity/larp/commit/6cf3e147f423f3097bdf56a60888d0cf2f4e924c) resolves the [reported regression](https://github.com/larpcity/larp/pull/3784#issuecomment-7644110002) in the tested public synthetic data. The merged PR head [a3a47144](https://github.com/larpcity/larp/pull/3784/commits/a3a4714435067bee7a40b77d7535315758950a8c) has the same wrapper and table bytes. I tested the released crate unchanged. The earlier local prefix API patch is unnecessary for these cases.

## What changed

The control is PR parent `6b17f56a7543fe8ccda2e81741f2aaf2c234d3bc` with fast-bcpack 0.1.2. The new head is `a3a4714435067bee7a40b77d7535315758950a8c` with 0.2.0. The six formats are BC1, BC3, BC4, BC5, BC6H and BC7. The input set contains 1,027 synthetic Darner GDK hash cases with block counts 1, 2, 17, 32, 64, 255, 256, 257 and 1024. The 49 BC2 rows are outside the wrapper's supported table set.

| Input related to the first stream | Cases per CPU | 0.1.2 wrapper | 0.2.0 wrapper |
| --- | ---: | --- | --- |
| Original or eight zero bytes after the consumed prefix | 2,054 | GDK match | GDK match |
| One nonzero byte, 31 mixed bytes or 257 nonzero bytes after the prefix | 3,081 | Error, destination unchanged | GDK match |
| First byte only, half the prefix or missing final consumed byte | 3,081 | Error, destination unchanged | Error, destination unchanged |
| One more complete stream immediately after the prefix | 1,027 | Error, destination unchanged | GDK match |

The last row appends a second copy of the original packed stream. In every case the 0.2.0 diagnostic decoder returned the same consumed byte count as the clean stream. Starting at precisely that offset decoded the second copy with its original consumed length and expected bytes. These checks exercise the decoder API and its LARP wrapper. They do not establish how an application chooses input ranges.

[Per-format matrix](matrix.tsv) and [raw row hashes](row-digests.txt) cover Linux native x86-64 on a Ryzen 9 9955HX, QEMU 10.2.1 with `-cpu max`, and the same QEMU with `-cpu max,avx2=off`. All three configurations agreed on every recorded result and consumed count. For the original eight inputs per fixture, the native and QEMU scalar outcomes matched the previous run's 8,216 wrapper decisions per CPU and version. The [new source checksums](sources.txt) include both crate archives, the two pinned wrappers, tables and the synthetic fixture sources. No title, save, user input or commercial asset was used.

## Reproduction

Use x86-64 Linux with AVX2, BMI1, LZCNT and POPCNT, Rust 1.100.1, QEMU user mode, Python 3.10+, Bash, curl, tar and sha256sum. [run.sh](run.sh) fetches fixed inputs into a new output directory, checks every SHA-256 before building, compiles the original wrappers, and runs the five wrapper tests and [matrix](check.rs) for both versions. Set `QEMU_X86_64` or `RUSTC` to an absolute executable path if needed. For an offline repeat, set `BCPACK_SOURCE_CACHE` to the absolute path of a previous output's `sources` folder.

```sh
bash run.sh ./repeat
(cd repeat && sha256sum -c ../row-digests.txt)
python3 -B summarize.py ./repeat | cmp matrix.tsv -
```

The test independently checks the original decoded bytes against the expected FNV-1a hash before using them for full byte comparisons. The wrapper receives a fresh patterned destination for every call. Every refusal must preserve every byte. [summarize.py](summarize.py) verifies row identity, format and size coverage, all outcomes, CPU agreement and the prefix length returned by the two dependency versions for every original case.

## Library runs

The [workspace results](verification.tsv) include Linux and Windows GNU library tests at both the dependency update and the merge. On the merged head, `larp-formats` passed 78 tests with four ignored on both targets. The Windows GNU HLE suite passed 590 tests with nine ignored. The extracted 0.2.0 crate in `repeat/head/fast-bcpack-0.2.0` passed 56 tests including its allocation check with `cargo test --locked --offline -- --test-threads=1` and cached development dependencies.

In a checkout of the pinned head, use `cargo test --locked -p larp-formats --lib -- --test-threads=1`. For Windows GNU, build each library with `cargo test --locked --target x86_64-pc-windows-gnu -p larp-formats --lib --no-run`, substituting `larp-hle` for the HLE suite. I used the MinGW POSIX linker with static runtime and UUID linkage, test debug info disabled, GE-Proton11-16 Wine and Xvfb. I ran each executable with `--test-threads=1`. The Windows-targeted results are from Wine. Native Windows, real content and throughput remain outside the experiment.

AI-assisted. Cache: NONE.
