# Byte comparison for the committed IEEE MED3 fix

All **234** DXIL containers emitted from Larp commit `fa1f26aed04d583bda40569ad671839b5c8ba22e` match their frozen reference files byte for byte. Every container also passed DXV again. There are **29** distinct SHA-256 hashes. The two independent builds used separate source exports and Cargo target directories and produced the same comparison table. [Committed fix](https://github.com/cjt42554-crypto/larp/commit/fa1f26aed04d583bda40569ad671839b5c8ba22e) · [Issue #4612](https://github.com/larpcity/larp/issues/4612)

The matrix combines 13 synthetic guest instruction shapes, three IEEE settings (untouched, explicitly cleared and explicitly set), two guest wave flags (32 and 64) and three host configurations (AMD mask 0, NVIDIA mask 0, NVIDIA mask 4). Each host configuration and guest wave combination has 39 rows. The frozen wave32 files came from the prior D3D12 hardware matrix. The frozen wave64 files came from the prior emitter-only matrix. The current comparison used CPU emission and DXV for both widths. [Byte-comparison table](comparison.tsv) · [Frozen signature table](frozen-signatures.tsv)

| Item | SHA-256 |
| --- | --- |
| Committed production `crates/larp-shader/src/emit/lower.rs` | `06aec56ef84368cbcadda861661c587631e7173c9aace2cfba55040594c49a0b` |
| Committed `crates/larp-shader/src/emit/buffer_tests.rs` before adding the replay test module | `6822aa61a400f617ab7186948201cf6ac4eff9ac0797685cb7aa1f08d6de762d` |
| Frozen reference patch, applied to base `9e67deae61b30935407fdf248085f8a98af71c78` | `1e45a3b34b82e3680106d7c8bc2fc04803256fbbfe43442d1dfc4c6e2e292b9e` |
| Frozen reference production `lower.rs` | `bb585c62ed7d1a9f92b900120115dd5be7abd5c1fea8985a70a5e19fa3377875` |
| Frozen signature table | `437bde90ac64e1c3f498e78f180bebe3e95dd43f7cd0b6b8655692b6b2e76fd9` |
| Reproduced byte-comparison table | `aa95ba45f765fb346fcc23adf9a11a2cefcfc6b8ef9d027a1a3b4fd0fcf51dfb` |

## Reproduce

Use Bash, Python 3.10+, Git, MinGW-w64 POSIX, `jq`, `rg`, and Wine with an initialized prefix. The recorded test used Rust 1.99.1 targeting `x86_64-pc-windows-gnu` and Wine from GE-Proton11-16. Set `MED3_SYSROOT` if the installed cross target uses a separate Rust sysroot. Set `MED3_DXV` to run DXV during replay.

```bash
git clone https://github.com/larpcity/larp.git
git -C larp fetch https://github.com/cjt42554-crypto/larp.git fa1f26aed04d583bda40569ad671839b5c8ba22e
export MED3_MINGW=/absolute/path/to/mingw/bin
export MED3_WINE=/absolute/path/to/wine
export MED3_WINEPREFIX=/absolute/path/to/wine-prefix
bash /absolute/path/to/reemit.sh larp /absolute/path/to/new-scratch
```

The script exports the pinned commit into a fresh scratch directory and adds the same replay test module used for the frozen reference. The test calls the production emitter with direct host configuration overrides. Comparison against the included frozen sizes and hashes is automatic. If regenerating the original matrix, set `MED3_FROZEN_DIR` to its absolute `runs/final` path to repeat the direct byte comparison. Set both `MED3_FROZEN_DIR` and `MED3_DXV` to reproduce every column in `comparison.tsv`.
