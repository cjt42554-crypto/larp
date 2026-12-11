# Pooled heap reuse across a newer cooldown

Larpmaster241 asked for overlapping growth attempts and a freed range that another caller can take while the newer retry is active. This reproduces that schedule at the pooled heap's normal `tiles` entry point. [Review request](https://github.com/larpcity/larp/pull/4620#issuecomment-7606851331) · [Original PR head](https://github.com/cjt42554-crypto/larp/commit/bcfdd6225f319fea79d94911047900a781e06d39)

The patch moves the existing fit-before-growth decision into `Pool::request` so the in-tree test can exercise the production selection and free-range code with an in-memory heap identity. It starts with a full heap and takes a returned range during both cooldown and retry, with a clock callback that fails the test if either fit reads it. Four separate control mutations made the exact state and range test fail as intended. A stale OOM reading the clock, a stale success resuming growth, checking growth before fit, and rejecting the exact deadline each trigger a different part of the test. The full Windows GNU crate ran all seven heap tests under Wine. [Unit tests](results/unit.log) · [Mutation controls](results/mutations.tsv)

## Driver replay

Three caller lifetimes overlap using rendezvous channels. The fixture supplies the logical clock at the ordinary pool-growth checks and injects `E_OUTOFMEMORY` at three `CreateHeap` calls. All successful creates go to the original device method. The production pool starts with one full heap, occupies at most three 128 MiB heaps at once, and releases each at teardown. The timeouts are failure guards for the rendezvous. The logical clock advances without sleeps.

| Event | Observed on both adapters |
| --- | --- |
| Initial and first retry OOM | A new cooldown starts with its deadline at logical 2,000 ms |
| Stale OOM from the initial epoch | The deadline holds without another clock read |
| Another caller after a lease is returned | Original heap 0 and offset 100,663,296 during cooldown and during retry, with zero clock reads and driver calls in both cases |
| Old successful creation during the current retry | Heap 1 installs, the current retry owns its state, and another request from the saturated pool still misses |
| Active retry returns | Heap 2 installs and the pool resumes normal growth |
| Teardown | 0 heaps held |

The adapters are Radeon `1002:13c0` with RADV 26.2.4 and RTX 5060 Laptop `10de:2d59` with NVIDIA 620.73.4. Both ran GE-Proton11-16 / VKD3D-Proton `020fc9441762f67+` and verified the physical adapter identity from the device's LUID. Only the injected HRESULTs, inter-thread gates and logical time are synthetic. [Radeon trace](results/radeon.txt) · [NVIDIA trace](results/nvidia.txt)

## Reproduce

Use a clone containing `bcfdd6225f319fea79d94911047900a781e06d39`, Rust compatible with the workspace, and Python 3.12 or later. Apply the test patch to that original head in a disposable checkout for the normal library tests.

```sh
git apply --unidiff-zero /path/to/pool-epoch-test.patch
cargo test --locked -p larp-gpu --lib heaps::tests::
```

For the driver replay prepare a separate checkout. Compile the fixture with `x86_64-pc-windows-msvc` for native Windows or the Windows GNU target and MinGW-w64 for Wine. Pass the DXGI vendor and device ID reported by the selected adapter in `HEAP_EPOCH_DEVICE`. Pass `1414:008c` to demand official Microsoft WARP. Use a fresh test process and run just the named fixture.

```sh
python3 prepare-fixture.py /path/to/larp scratch-source --patch pool-epoch-test.patch
cd scratch-source
cargo test --locked -p larp-gpu --lib heaps::epoch_fixture::concurrent_growth_reuses_the_freed_range -- --exact --ignored --nocapture --test-threads=1
```

`check-mutants.py` takes a scratch directory with the patched source at `src` and the path to a Rust compiler. It isolates the actual allocator and test from the Windows dependencies, leaves the checkout alone, and writes the four control outcomes and logs under the scratch directory.

## Normal fit cost

The earlier healthy-fit benchmark ran against the original PR head and the regression patch. Each Windows GNU release executable was built from its exact snapshot with Rust 1.99.1 and ThinLTO. Both use the same counter immediately before the native driver call. The first attempt at sharing a Cargo target reused the base executable and was discarded before timing. The reported comparison used separate targets, distinct executable SHA-256 values and the expected six vs seven passing heap tests. [Benchmark sources](cost/) · [Executable hashes](results/paired/executables.sha256) · [Baseline tests](results/base-release-tests.txt) · [Candidate tests](results/candidate-release-tests.txt)

Paired processes ran on CPU 31 with their own real 128 MiB heaps. Each adapter had two 32-pair A/B runs with reversed process launch order and two A/A controls. Every timed batch did 100,000 take/drop operations and counted zero driver calls. The original code and regression patch kept the expected heap identity and offset in both controlled layouts.

| Physical adapter | One empty free range | Fragmented free ranges |
| --- | ---: | ---: |
| Radeon | −7.99% to −7.27% | −1.49% to −1.48% |
| NVIDIA | −7.32% to −7.25% | −1.54% to −1.04% |

Ranges summarize the two run medians of paired percentage changes. The A/A run medians range from −0.14% to +0.47%. The fragmented distributions partly overlap. The observed changes describe these CPU fit/drop loops without GPU submissions. [Raw pairs and summary](results/paired/)

Repeat with the supplied benchmark scripts from a scratch copy. Use the Windows GNU Rust target, a MinGW-w64 compiler, and a Wine prefix with DXVK and VKD3D-Proton. Set `HEAP_FIT_MINGW_CC`, `HEAP_FIT_MINGW_CXX`, `HEAP_FIT_MINGW_AR`, and optionally `HEAP_FIT_SYSROOT` as needed. Put the matching binutils on `PATH`.

```sh
cd cost
python3 stage.py /path/to/larp base
python3 stage.py /path/to/larp candidate
bash build.sh base
bash build.sh candidate
python3 measure.py radeon --wine /path/to/wine --prefix /path/to/prefix --fits-only --output replay-ab
python3 measure.py radeon --wine /path/to/wine --prefix /path/to/prefix --fits-only --output replay-ba --reverse-start
python3 measure.py radeon --wine /path/to/wine --prefix /path/to/prefix --fits-only --output replay-aa --second base
python3 measure.py radeon --wine /path/to/wine --prefix /path/to/prefix --fits-only --output replay-aa-reverse --second base --reverse-start
python3 summarize.py replay-*/pairs.tsv
```
