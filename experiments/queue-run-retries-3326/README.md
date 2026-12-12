# Late submission preparation after #3326

Two incremental changes extend the [in-place planner](https://github.com/cjt42554-crypto/larp/commit/80f1aad68e17f09d46f2bdb71d6b377487f1c9d1). The first avoids collecting ranges for a cut that a later Run already blocks. The second reduces the work needed for a prefix whose reads are far from the remaining title writes. This is CPU preparation for synthetic host lists. None of the timed calls submit GPU work.

- [Defer the prefix](https://github.com/cjt42554-crypto/larp/commit/539da7433e11d36f2f163329dbffb78fcebc2b42) preserves the original retry budget. When the suffix contains a Run, the candidate consumes an attempt and leaves `prefix_end` where it was. A later eligible attempt takes all the skipped lists at once, including the list with the Run. [First patch](candidate-early.patch)
- [Filter reads](https://github.com/cjt42554-crypto/larp/commit/c9bf094da9af638f436fc17795f7ec0285de1a50) builds the enclosing range of all valid title writes in the remaining suffix. That suffix can only shrink. A prefix read outside its enclosing range can never intersect a later suffix write. The per-write check remains in place for gaps. [Incremental patch](candidate-followup.patch)
- The entire series merges as one file on main [35746f06](https://github.com/larpcity/larp/commit/35746f06691f80007b0e9f7753aaadeacc196983). [Cumulative patch on that main](stack-on-main.patch) includes earlier work on stopping at the last target and merging ranges in place. The two new commits can be reviewed individually.

## Correctness

The [independent oracle](oracle/README.md) compared each of four variants against 4,096 complete boundary vectors and 14,217 candidate decisions. All four variants agreed, including 371 inputs that produced a split. In the two deferred variants 3,954 rejected candidates each skipped a prefix merge. The [new retry regression](three-run-retries-test.patch) places a conflict before the first candidate, inside the skipped section and on the Run list itself. It exercises both the fourth-attempt success and the fourth-attempt rejection. [Eight deliberate changes](oracle/reference/mutations.tsv) to frontier handling or retry accounting triggered the expected failures.

Targeted release builds passed 6/6 or 7/7 planner tests across the four local branches, and 3/3 on unmodified main followed by 7/7 on the local integration tree. Each of these six executables also ran the opt-in queue suspend test once on physical Radeon and once on NVIDIA through VKD3D-Proton. These 12 hardware checks exercised the existing queue test, a separate check from the range oracle. [Variant receipts](suites.tsv) · [Unmodified main and integration](main-suites.tsv)

## Timings

Each cell is a median percentage change in preparation time over the 24 permutations of four implementations. Negative values indicate less time. The two middle columns compare only the two new changes against the in-place parent. The last column compares the complete series with upstream and spans two separate runs on each of the two cores. The two experiments use separate executables.

| Synthetic workload | New pair vs in-place, CPU 11 | New pair vs in-place, CPU 29 | Complete series vs main, four median range |
| --- | ---: | ---: | ---: |
| copy2 | −9.05% | −9.43% | −20.85% to −19.89% |
| copy48 | −17.44% | −17.48% | −90.24% to −90.03% |
| copy48-blocked-wide | −48.85% | −49.34% | −81.82% to −79.89% |
| retry-fanout-accept | +1.33% | +1.24% | −97.56% to −97.50% |
| retry-fanout-blocked | −2.81% | −2.84% | −4.12% to −3.82% |
| overlap | +1.38% | +1.35% | −32.35% to −31.74% |

**The cost of the extra scan is visible.** The accept case has 128 prefix lists followed by 128 lists with 64 small copies each. The envelope spans the prefix reads and filters little. An accepted first candidate requires inspecting 8,192 title writes. In the blocked case, a Run at list 131 rejects four consecutive candidates. The envelope-only version examines 32,384 write entries there and took 5.86–5.98% longer than the in-place parent. Deferring the prefix first avoids that scan entirely. The largest measured median regression for deferral alone was below 0.5% on these 49 workloads. It can be evaluated independently of the read filter.

The combination reduced the median relative to the in-place parent in 35 of 49 cases on CPU 11 and 36 on CPU 29. Relative to unmodified main the whole series had lower medians across the 49 cases in each of the four runs. The large improvement for an accepted early cut includes the earlier change to stop accumulating ranges after the final split target. Dense ranges can still require more temporary memory before compaction than the original implementation.

The [timing fixture](parts.rs) uses actual HostList deferred operations, a mock command list and a synthetic Line. The timed region includes the minimum-weight check, cloning ranges under the line lock, summary construction, the selected planner and temporary object destruction. It excludes list construction, draw submission, GPU execution and the real application's scene distribution. A single Ryzen 9 9955HX ran Windows GNU release executables under GE-Proton11-16 Wine, pinned to logical CPUs 11 and 29 on separate physical cores in the same L3 group. These timings do not imply an FPS or frame pacing change.

[CPU 11](cpu-11/summary.tsv) · [CPU 29](cpu-29/summary.tsv) · [Main comparison 11](stock-cpu-11/summary.tsv) · [Main comparison 29](stock-cpu-29/summary.tsv) · [Repeat 11](stock-replica-11/summary.tsv) · [Repeat 29](stock-replica-29/summary.tsv)

## Reproduce

Use Bash, GNU coreutils, Git, tar, patch, Python 3.12+ with assertions, and a Rust 1.100.1 toolchain. Run `bash verify.sh` to regenerate the timing tables from all 28,224 observations and check the suite counts. Adding a Git repository with both pinned commits, `bash verify.sh /path/to/larp`, also builds and runs the native oracle and checks the exact source digests of the test fixtures. If needed, fetch `80f1aad68e17f09d46f2bdb71d6b377487f1c9d1` from the linked fork. The main and incremental versions of the probe use the same [measurement source](parts.rs) with different arm lists. Their [source identities](identities.txt) and [stock comparison identities](stock-identities.txt) are checked by the verifier.

To repeat timings, choose new directories outside any checkout and a CPU allowed on the host. With a working MinGW POSIX compiler, Rust Windows GNU target, cached dependencies and an isolated Wine prefix, run from this folder.

```bash
python3 -B assemble.py /path/to/larp /path/to/incremental
python3 -B stock.py /path/to/larp /path/to/stock
export CARGO_INCREMENTAL=0 CARGO_PROFILE_RELEASE_DEBUG=0
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
cargo test --manifest-path /path/to/stock/Cargo.toml --release --locked --offline -p larp-gpu --target x86_64-pc-windows-gnu --lib --no-run
taskset -c 11 xvfb-run -a wine /path/to/built/test.exe --test-threads=1 --ignored --nocapture --exact host::sendprep::planner_probe::paired_host_list_preparation > stock.log 2>&1
python3 -B analyze.py --stock stock.log ./result
```

Use the executable Cargo reports. To repeat the incremental run change the manifest path, use its own executable and omit `--stock` from the analyzer. Each fixture checks the known cut boundaries before timing. For the separate functional checks, build an ordinary source export containing only the corresponding patch. Filter its release tests to `host::sendprep::tests::` for the planner or explicitly run `--ignored --exact queue::tests::suspend_returns_once_the_flights_in_the_air_have_landed` with an initialized D3D12 device. Require one pass with zero ignored for each physical check.

AI-assisted. Cache: NONE.
