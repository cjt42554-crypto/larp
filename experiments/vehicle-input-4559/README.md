# Controller B while driving in Larp

The #4559 report is on Windows Stable `v1.3.0`. The attached log reports build `f2d29fea48a9` and keyboard driving on. The independent confirmation also names that commit and explicitly enables keyboard driving with mouse and keyboard. Neither report identifies its saved controls profile or confirms Backspace in that session. #3227 was closed into #3610. One #3227 participant reports that Backspace worked for them. The #3610 reporter separately confirms that Ctrl scrolls down in a vehicle customization shop. [#4559](https://github.com/larpcity/larp/issues/4559) · [Confirmation](https://github.com/larpcity/larp/issues/4559#issuecomment-7548279794) · [#3227 routing](https://github.com/larpcity/larp/issues/3227#issuecomment-7532468880) · [Backspace report](https://github.com/larpcity/larp/issues/3227#issuecomment-7546184404) · [Shop report](https://github.com/larpcity/larp/issues/3610#issuecomment-7531802455)

The [ready-to-fetch combined commit](https://github.com/cjt42554-crypto/larp/commit/a2fa2e32f0e8fe973db023c4f86c7c65c59fb483) retains both source PRs as Git ancestors. Its final `mouse.rs` was compared byte-for-byte with the resolved source under test.

## CPU mapping check

These results use Larp's actual Classic and Modern entries, binding parser, `eval_buttons`, trigger code and `apply_driving_overrides`. `B` below means the virtual Xbox button. Each sampled frame reads ordinary keyboard virtual keys and simulated vehicle, camera or HUD state. This measures what Larp sends to the virtual pad. The fixtures do not observe the title receiving the input or closing its phone UI.

| Source | Classic L/R Ctrl on foot | L/R Ctrl driving | L/R Ctrl with cinematic flag | L/R Ctrl while a radial wheel is open | Classic Backspace while driving |
| --- | --- | --- | --- | --- | --- |
| `v1.3.0` `f2d29fea`, pinned `main` `be926498`, newer `main` `fa29b64e` | B | No B, left Y −1 | No B, left Y −1 | No B, left Y −1 | B |
| #3247 exact `7edf846` | B | B and left Y −1 | B, left Y remains neutral | B and left Y −1 | B |
| #3173 exact `0bb6fe6` | B | No B, left Y −1 | No B, left Y −1 | No B, left Y −1 | B |
| Both with integration patch | B | B and left Y −1 | B, left Y remains neutral | B and left Y −1 | B |

Modern PC uses Ctrl for Xbox LS on foot and the same lean input at the wheel. The corrected combination keeps Ctrl from emitting LS during ordinary driving, including with the wheel open. In the cinematic case it returns to LS. In both real profiles, Backspace emits B through `cancel`; Modern's default `R` also emits B. In Classic, pressing the physical `B` key emits Xbox X. Rebinding the Xbox B entry to `Y` emits B during driving in the model, and setting `cancel = none` removes the Backspace route. An earlier #3247 tester observed that holding a separately bound B button in the normal camera made the character duck in a car and on a motorcycle on v1.2.6-rc.1. Normal driving with B plus lean is an intentional tradeoff in #3247. [Selected input matrix](results/selected-inputs.tsv) · [#3247 B-only gameplay report](https://github.com/larpcity/larp/pull/3247#issuecomment-7510771062)

With #3173, a recognized shop or pause state and an unknown HUD result both disable the driver overrides. An uninstalled HUD probe keeps ordinary driving enabled. The current wheel logic yields D-pad Left to RB when Tab opens the radial wheel, while an existing Q hold can keep D-pad Left latched. The older head `05deae5` yielded on any open wheel, including a wheel opened by Q itself. The current `0bb6fe6` retains the later latch and its input test. [#3173](https://github.com/larpcity/larp/pull/3173) · [Earlier playtest and correction](https://github.com/larpcity/larp/pull/3173#issuecomment-7521256400) · [Latest HUD state policy](https://github.com/larpcity/larp/pull/3173#issuecomment-7534246954)

## Combination at the current PR heads

Merging either PR first onto `be926498` produces the same automatic tree `684dd7e695f14b1c621299885e196d5af803e23e` with no textual conflict. The original integration note was for `05deae5`; both problems still reproduce with #3173 at `0bb6fe6`. [Original integration note](https://github.com/larpcity/larp/pull/3247#issuecomment-7516544600)

1. Six #3247 test calls use the prior six-argument `eval_buttons` signature and produce `E0061`. Pass `yield_radio = false` after `cinematic` in those tests to keep their original conditions.
2. The auto-merge places the lean assignment inside the `else` of the #3173 cinematic-or-wheel branch. After the signature fix the original radial-wheel test and the new Ctrl case fail because an open radial wheel skips lean. Place the assignment after the trigger branch with its own `if !cinematic` condition. This preserves normal and wheel lean and gives the stick back in the cinematic condition.

The resulting CPU harness passes 10 tests, including both #3247 tests, the four #3173 input tests and the `HudMenuState` test. The exact `discard_motion` logic is included for checking the radio latch reset. Its host accumulator-clear call uses a no-device stand-in. The combined `larp-hle` crate also built with Windows GNU Rust and ran under Wine. The `gameinput` filter passed 123 tests with two ignored. The separate HUD state test passed. [Integration patch](integration/integration.patch) · [Harness outcomes](results/unit-test-stages.tsv) · [Combined crate tests](results/full-crate-tests.tsv)

## Reproduce

Use a fresh `full-history` Git checkout in this directory containing the pinned tag, both main SHAs and both PR heads. A blob-filtered fetch from GitHub works. The historical replay uses `05deae5d95840baa404c05ae0e3dd503e7202cd6`. The scripts below perform the audit with a Rust edition-2024 compiler. Set `RUSTC` if it is outside `~/.cargo/bin/rustc`.

```sh
bash merge_trees.sh
python3 make_combined.py
for snapshot in release main latest historical pr3247 pr3173; do
    python3 verify_input.py "$snapshot"
done
# Expected compile failure and then expected test failures.
python3 verify_input.py integrated --mouse integration/git-auto.rs --label git-auto --compile-only
python3 verify_input.py integrated --mouse integration/signatures-only.rs --label signatures-only
python3 verify_input.py integrated --mouse integration/combined.rs
python3 summarize.py
```

`bash full_test.sh` runs the full `gameinput` filter and the HUD state test with a Windows GNU Rust sysroot, MinGW and Wine. In another environment set `INPUT_AUDIT_MINGW` (the tool directory), `INPUT_AUDIT_SYSROOT`, `INPUT_AUDIT_WINE` and `INPUT_AUDIT_WINEPREFIX`.
