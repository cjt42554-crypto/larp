# Exhaustive GPU readback for normalized buffer loads

[PR #5515](https://github.com/larpcity/larp/pull/5515) changed normalized division to a split reciprocal. This isolated test uses the existing typed-buffer loader and D3D12 test runner to compare **every** 8-, 10- and 16-bit signed and unsigned input on two physical adapters. It adds an ignored test to a disposable source export. No production change is needed.

| Source | AMD differences / 133,632 | NVIDIA differences / 133,632 | Sum of six DXIL byte lengths |
| --- | ---: | ---: | ---: |
| [Parent `c50948c1`](https://github.com/larpcity/larp/commit/c50948c19c7dd8262e37273620bd2e1d90e5f4aa) | 0 | 0 | 15,276 |
| [Merged `fd9ea6be`](https://github.com/larpcity/larp/commit/fd9ea6bebe7a5873cac8c48fbd6686e7ba0b94b7) | 0 | 0 | 15,032 |
| [Follow-up main `5a58cdce`](https://github.com/larpcity/larp/commit/5a58cdce4cc0caf9c25b649778086c44e8be468c) | 0 | 0 | 15,032 |
| Merged with one f32 reciprocal as a negative control | 2,310 | 2,310 | 15,000 |

The negative control missed 126 UNORM8, 16 SNORM8, 24 UNORM10, 96 SNORM10, 512 UNORM16 and 1,536 SNORM16 codes on each adapter. For example, UNORM16 code 257 returned `0x3b808080` when the nearest result is `0x3b808081`. [Individual results](results.tsv) include the first mismatch per format. The 244-byte difference in this small selection does not measure runtime speed.

The fixture obtains the physical device LUID, requires a hardware adapter, records vendor and device IDs, and selects the matching shader test vendor. Missing hardware fails the test. It emits one shader per format and calls the existing root-constant and readback harness in batches of at most 1,024 codes. Each batch checks cardinality and every returned word. Signed codes use two's complement with both negative endpoints mapped to −1.0. [An integer rounding check](integer_oracle.py) independently verified all 133,632 reference patterns.

## Reproduction

Use a repository containing the three commits, Python 3, Git, Rust 1.100.1, DXC and a Windows SM 6.6 D3D12 hardware test environment. In a Bash shell set `REPO` to the clone and start in this kit's directory. Each run needs a new source directory. Choose one row and its matching role.

```sh
kit="$PWD"
revision=fd9ea6bebe7a5873cac8c48fbd6686e7ba0b94b7
role=merged
mkdir "$role"
git -C "$REPO" archive "$revision" | tar -x -C "$role"
python3 integer_oracle.py
python3 install-test.py "$role"
(
    cd "$role"
    cargo test --locked -p larp-shader --lib -- \
      --ignored --exact emit::buffer_tests::gpu::physical_quotients::normalized_patterns \
      --test-threads=1 --nocapture
) > "$role.txt" 2>&1
python3 summarize.py "$role.txt" "$role"
```

Use `parent`, `merged` or `tip` for the first three rows. For `merged-control`, use the merged commit and run `python3 negative-control.py "$role"` on its disposable export before installation. That last Rust test is expected to fail. The summarizer checks the per-format counts, first mismatch examples, adapter and test status. Each adapter requires a fresh process. The file paths in the captured test stream stay local.

These runs used the Windows GNU target, MinGW-w64 POSIX and GE-Proton11-16 Wine under Xvfb, with VKD3D-Proton `020fc9441762f67`. The adapters were AMD `1002:13c0` (RADV 26.2.4) and NVIDIA RTX 5060 Laptop `10de:2d59` (620.73.04). No game, WARP or native Windows session was used. This experiment covers six synthetic typed-buffer load programs.

## Related checks

On a separate local trial merge of `53893469` with `b4f5949d`, the same exhaustive readback passed on both devices. A [test-only change to the CPU reference](https://github.com/cjt42554-crypto/larp/tree/4b13007cf8ae09baed499ff664acf1a92682fe9d/experiments/windows-gnu-tests) allowed the old Windows GNU `fmaf` prelude to pass. With that change and this ignored test installed, the broader shader suite had 272 passes and 7 ignored on NVIDIA. On RADV it had 269 passes, 3 failures and 7 ignored. The three failures concern a lane-count test, legacy signed zero and point sampling. All three also failed in each of three fresh processes on **unmodified** `b4f5949d` on RADV, and passed in all three on NVIDIA.

AI-assisted.
