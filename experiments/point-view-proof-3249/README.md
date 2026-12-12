# Two zero-LOD cases on a runtime shader resource view

[The review of #3249](https://github.com/larpcity/larp/pull/3249#pullrequestreview-6311838865) asks for both literal-zero forms to keep `SampleLevel` unless the runtime SRV has a proven zero clamp. The [emitter regression](https://github.com/cjt42554-crypto/larp/commit/1c57b2877f582d8706c66c8aaa4367ee85c8d41d) makes that requirement executable on `feee14507401eaed1a9aec36aacb9fc57df4a24f`. The [comparison commit](https://github.com/cjt42554-crypto/larp/commit/eb7e6de97baa8156a9bd5c711daa2868932e9697) takes the sampler path for every unproven case. Both commits are for review.

The comparison effectively disables this optimization on this head. It also gives up the point-filter workaround, including the 158 near-boundary coordinates that differed on RADV with a default 80-wide view. The existing host switch, diagnostics and cache settings stay in place to isolate the emitter. They would need to agree with any shipping policy. The [metadata review](metadata.md) discusses when a positive guarantee could safely follow the effective runtime descriptor.

## What the tests establish

On the current PR with the [first patch](patches/point-level.patch), the two new assertions for `image_sample_lz` and an explicit `image_sample_l +0` both fail. A root constant carrying zero at runtime keeps the sampler, and the existing explicit image load still emits a load. With the [second patch](patches/no-fold.patch), all 27 tests in the emitter group pass without a device. The shader cache incorporates this entire source file. Cache: FULL.

I then ran a [standalone synthetic view test](patches/point_views.rs) using the [test-only texture setup](patches/texture.patch). Both GPU paths agreed with their own reference on every fallback result. Every named DXIL container passed DXV and matched the compiler input captured by VKD3D-Proton. The fallback emitted byte-identical DXIL to the corresponding switch-off sample for all three opcodes with the switch either way.

| Texture view and coordinate set | PR with loads requested | Sampler control with loads requested |
| --- | --- | --- |
| Minimum LOD 1 or 2, most detailed mip 0, each static-zero instruction | 398 of 398 reads zero per view on each adapter | 398 of 398 match the nonzero mip label |
| Runtime LOD zero, all five views | Matches switch-off result | Matches switch-off result |
| Default view, 316 edge coordinates, static-zero instruction on RADV | 158 differences | Zero differences |

Each of four captures includes 11,940 results across the three instructions, two switch values, five views, and 398 coordinates. Both adapters and both variants total 47,760 labels and 24 shader cases. A separate build from a clean export reproduced the three evidence tables byte-for-byte. The original variant's two output hashes also match the [earlier direct PR captures](https://github.com/cjt42554-crypto/larp/blob/9a33a4529cef4b9badd3a7eab061afe45c2e89ad/experiments/point-view-levels-3249/capture-sha256.tsv).

[All per-view differences](evidence.tsv) · [DXIL, SPIR-V, validator and instruction details](shader-sha256.tsv) · [Device and output hashes](capture-sha256.tsv)

## Library results

[Suite receipts](suites.tsv) cover the two variants before adding the ignored physical test. NVIDIA reported 135 passes and the two expected failures on the first patch, then 137 passes and zero failures. Radeon reported 134 passes and three failures, then 136 passes and one failure. The remaining Radeon failure concerns the separate MED3 signed-zero case with a NaN input, present on both arms. Each library run ignored four tests. With the GPU intentionally disabled, the full suite reports 12 additional missing-device failures on each arm. The focused 27-test group contains no such tests.

These synthetic views establish the conditional difference. They provide no evidence about the frequency of clamped views in real content. The five-file mainline conflict remains outside the comparison. No game or native Windows session was used.

## Reproduce

Use a local clone with the pinned commit, Rust 1.100.1 with Windows GNU, MinGW, Python 3.10+, Bash, Git, sha256sum, Xvfb and a disposable Wine prefix with working DXVK and VKD3D-Proton. The reported runs used GE-Proton11-16, VKD3D-Proton `020fc9441762f67`, NVIDIA 620.73.04 and RADV 26.2.4. Use a new output folder outside Git checkouts. The physical probe asserts the expected adapter IDs `1002:13c0` and `10de:2d59` and refuses software adapters. A different device needs its expected ID in the fixture and the analyzer.

```bash
export POINT_WORK=/path/to/new-output
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS="-Clink-arg=-static -Clink-arg=-luuid"
bash build.sh /path/to/larp "$POINT_WORK"
export POINT_PREFIX=/path/to/initialized/prefix
export POINT_WINE=/path/to/wine DXC=/path/to/dxc DXV=/path/to/dxv
bash physical.sh radeon
bash physical.sh nvidia
python3 -B summarize.py "$POINT_WORK/capture" --out "$POINT_WORK/results"
```

For the focused emitter check, run each of `original-lib.exe` and `fallback-lib.exe` through the same Wine launcher with `--test-threads=1 emit::lower::int_image_load_tests::`. The original build is expected to return a failing status. The final two binaries add the ignored hardware test. Its readbacks and compiled artifacts stay local. [The analyzer](summarize.py) checks the label range, mip, texture opcode, LOD source, validator, matching driver dump, coordinates and equality with the reference. Only source, patch files and numeric receipts are distributed.

AI-assisted.
