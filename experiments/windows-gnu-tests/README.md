# Windows GNU test portability

Two independent failures appeared in a Windows GNU / Wine run while checking an F10 change. Both failures reproduced without the menu change. Each proposed change affects one test. No production I/O, shader lowering or cache keys change.

| Test | Baseline on this runner | Proposed change and result |
| --- | --- | --- |
| [Sampler reader handoff](sampler/README.md) | The first Win32 unlock released the lock. The second returned error 33. The reader still received every record. | [Close the test writer](https://github.com/cjt42554-crypto/larp/commit/e526131cfc9328713ed80908ea97fab5e2ae0641). All 12 sampler-list cases passed. The two-process witness read all 201 entries in order. |
| [Normalized quotient reference](quotient/README.md) | Linked MinGW-w64 `fmaf` disagreed with exact fused rounding on 15,441 of 131,054 inputs to the existing CPU prelude. | [Widen the high product and the sum in the test](https://github.com/cjt42554-crypto/larp/commit/529559cf89b88d0c4037765f7eeaca165c51bad2). The widened calculation agreed with an independent integer oracle throughout that finite loop. |

The six Linux and Windows GNU numerical fixtures ran twice with the same outputs. The Windows GNU binaries used default code generation, the explicit `+fma` target feature or optimization alone. The standard and optimized Windows GNU binaries reproduced the discrepancy. The explicit hardware FMA case passed. Neither change requires changing application compiler flags.

## Combined verification

The two test changes were applied to main `75d6c439d1cd11e3d6c8bf1c65a15d0207298c8f` merged with the [F10 fix](https://github.com/cjt42554-crypto/larp/commit/d732de1885540596384e8f10ed0019e8e736c63c) for [#6153](https://github.com/larpcity/larp/issues/6153). The tested Git tree was `e74bb15546db50fbe63bdf8c900148ada00f6194`. All 712 source files matched the exported tree. Only the typed settings, input and menu files, and the two test files differ from main.

| Check | Result |
| --- | --- |
| Workspace tests, 36 harness reports | 2,340 passed, 0 failed, 77 ignored |
| Of those, GPU / HLE / shader | 854 / 585 / 271 passed |
| Diagnostic workspace check | Passed |
| Release application build | Passed |

Compiler warnings remained. The test totals count Rust harness results, which can include tests that conditionally return early when a particular graphics backend is unavailable. They do not assert that every backend ran. The runner used a private Wine 11.0 Staging prefix (GE-Proton11-16), VKD3D-Proton, the physical NVIDIA adapter `10de:2d59` and Xvfb on Linux. No game was started. Native Windows and WARP were outside this integration run.

## Rebuild the integration

The two linked fixtures above can be reproduced separately. For the combined source export, use Git with `merge-tree --write-tree` and an existing clone containing the pinned main commit and the menu commit. Fetch the latter if needed. The script uses a temporary index. It does not switch branches or change a working tree.

```sh
git -C "$REPO" fetch --no-prune --no-tags https://github.com/cjt42554-crypto/larp.git refs/heads/fix/f10-alt-enter
bash integrate.sh "$REPO" ./combined
cd combined
```

With Rust 1.100.1, the Windows GNU standard library, MinGW-w64 POSIX, DXC and a dedicated headless Wine runner, these are the Cargo invocations. Set `CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUNNER` to the runner and configure the cross-linker and C/C++ compilers for the target.

```sh
export CARGO_PROFILE_TEST_DEBUG=0 CARGO_INCREMENTAL=0 RUST_TEST_THREADS=1
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
cargo test --workspace --no-fail-fast --locked --target x86_64-pc-windows-gnu
cargo check --workspace --features diagnostics --locked --target x86_64-pc-windows-gnu
cargo build --release -p larp --locked --target x86_64-pc-windows-gnu
```

AI-assisted. All inputs and handoff records were synthetic.
