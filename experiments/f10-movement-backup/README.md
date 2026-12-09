# F10 backups preserve the active movement keys

A Custom profile can contain both `move_up = W` and its supported legacy spelling `moveup = Up, Mouse4`. At runtime, `key_list` resolves `moveup` first. The F10 row and settings export both use `format_binding`, which resolves `move_up` first. Restoring that export removes both spellings and writes `move_up = W`. The active binding changes immediately and remains changed after the file is read again. [Movement resolver](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/crates/larp-hle/src/modules/gameinput/mouse.rs#L852-L872), [F10 row](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/crates/larp-hle/src/settings/menu.rs#L1091), [export](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/crates/larp-hle/src/settings/share.rs#L111-L118), [import writer](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/crates/larp-hle/src/modules/gameinput/mouse.rs#L1546-L1557).

The patch formats the four movement rows from the resolved live `Bindings`. This preserves effective aliases, the runtime fallback from an unrecognized key to the other spelling, explicit unbinding, and the order of multiple distinct keys. The existing importer writes the resolved keys in the canonical spelling. The existing F10 row and backup exporter are the two callers that consume the formatted text. [Binding formatter](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/crates/larp-hle/src/modules/gameinput/mouse.rs#L1374-L1405), [export formatter](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/crates/larp-hle/src/modules/gameinput/mouse.rs#L1441-L1450).

## Results

| Movement row | Effective keys before | Stock F10 export and keys after restore | Fixed F10 export and keys after restore |
| --- | --- | --- | --- |
| Forward | Up, Mouse4 | W | Up, Mouse4 |
| Backward | Unbound | S | Unbound |
| Left | A, Left | A, Left | A, Left |
| Right | D | Right | D |

The portable fixture produced this result at `main` **26f9a8e2b399cefb8937544d9692dfecd45c3feb** and tag `v1.3.0` **f2d29fea48a920b608c2e750d25ebfe06e0288c2**. `mouse.rs`, `gameinput.rs`, and `settings/share.rs` have identical content in these snapshots. The fixture reuses the production parse and input functions, binding formatter, settings render and parser, Controls import dispatch and disk writer. It supplies an isolated store in place of host initialization and checks the actual saved file by reading and applying it again. The input is synthetic.

On current main, the Windows GNU test executable ran under GE-Proton11-16's Wine 11.0 Staging. The new in-tree test uses a separate process and a temporary `controls.ini`, then runs the installed binding reader, F10 snapshot, render, save and import. Its additional right-movement case is canonical-only and uses both Right and D. The stock test failed after import with forward W and backward S. The candidate passed. The candidate also passed all 14 settings-sharing tests and 117 input tests, with two input checks that require a connected PlayStation controller ignored by their existing attributes. The measurements cover the HLE and settings paths on a Windows executable under Wine.

## Portable reproduction

Use two checkouts of one pinned revision. Run the scripts from this directory with a Rust compiler supporting edition 2024. The portable runs used Rust 1.99.1.

```sh
python3 reproduce.py /path/to/stock
git -C /path/to/fixed apply --unidiff-zero /absolute/path/to/movement-aliases.patch
python3 reproduce.py /path/to/fixed
```

The stock run exits with code 101 at the assertion that restoring a backup must preserve active keys. The candidate exits with code 0. It parses both virtual-key and mouse-button input and preserves the unrelated `jump` setting. The portable fixture demonstrates duplicate Up and Mouse4 entries, alias priority, explicit unbinding and invalid-alias fallback.

The same in-tree test can be run with `cargo test --locked -p larp-hle settings::share::tests::a_movement_backup_keeps_the_active_keys -- --exact` on Windows. To check the stock failure in a separate clean checkout, use `git apply --unidiff-zero test-only.patch` on the pinned source and run that command. `movement-aliases.patch` includes the test.

## Related upstream work

- The documented backup includes custom bindings and the example controls allow multiple keys per movement direction. A prior member reply describes the runtime priority of other legacy aliases. The synthetic fixture covers movement backup behavior. [Settings sharing](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/docs/controls-and-input.md#L47-L48), [example movement bindings](https://github.com/larpcity/larp/blob/26f9a8e2b399cefb8937544d9692dfecd45c3feb/docs/controls.example.ini#L18-L23), [legacy alias behavior](https://github.com/larpcity/larp/issues/422#issuecomment-7448958505).
- #2535 adds extra bindings that are absent from the current export and still uses the existing formatter for the movement rows. #2626 shares the live controls store between the F10 writers. #4207 changes the separate Default hint. #2045 changes how an already-active mouse movement key is consumed. [#2535](https://github.com/larpcity/larp/pull/2535), [#2626](https://github.com/larpcity/larp/pull/2626), [#4207](https://github.com/larpcity/larp/pull/4207), [#2045](https://github.com/larpcity/larp/pull/2045).
- Draft #3147 changes the row schema and covers the common valid collision by choosing `moveup` as the canonical spelling. At its head `496f969a`, runtime still skips an unrecognized first spelling while F10 formats that entry as the default. `moveleft = NotAKey` with `move_left = A, Left` therefore still loses Left when backed up at that head. The direct movement result is a shared acceptance test for either layout. [Draft #3147](https://github.com/larpcity/larp/pull/3147), [runtime resolver at its head](https://github.com/larpcity/larp/blob/496f969a0c1955aaf5e08853238c8c8a4c0c6a2a/crates/larp-hle/src/modules/gameinput/mouse.rs#L931-L948), [formatter at its head](https://github.com/larpcity/larp/blob/496f969a0c1955aaf5e08853238c8c8a4c0c6a2a/crates/larp-hle/src/modules/gameinput/mouse.rs#L1401-L1425).

[Complete production and test change](https://github.com/cjt42554-crypto/larp/commit/3f55dcb1f8e72fdc827c743a53c23ca1597ec427).
