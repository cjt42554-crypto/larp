# F10 frame-rate cap and Linux launcher defaults

The six F10 caps on main commit `b4f5949d428947883898a41889495741b4473550` survive a live edit and a fresh process. The stock Linux launcher exports a 60 FPS override when `LARP_FRAME_RATE` is missing or empty. F10 then shows a locked 60 and the clock uses that cap while the saved value stays intact. The launcher's export is identical in the parent of #6109. [F10 table](https://github.com/larpcity/larp/blob/b4f5949d428947883898a41889495741b4473550/crates/larp-game/src/settings.rs#L401-L420) · [Launcher default](https://github.com/larpcity/larp/blob/b4f5949d428947883898a41889495741b4473550/linux/run.sh#L240)

PR #2242 at `496e1de90d7caca862964ba46108ed923e35ced6` keeps that fallback. A missing, blank or commented option still locks F10 at 60. Its whitelist accepts 30, 40 and 60. Values 15, 20, 25 and `default` warn and fall back to 60. An explicit environment value such as 20 takes precedence and works. Its test explicitly expects the 60 fallback for malformed input and a missing file. Its Linux documentation lists the allowed values and precedence. [PR selection](https://github.com/larpcity/larp/blob/496e1de90d7caca862964ba46108ed923e35ced6/linux/run.sh#L208-L221) · [Tests](https://github.com/larpcity/larp/blob/496e1de90d7caca862964ba46108ed923e35ced6/linux/tests/options-ini.sh#L231-L256) · [Linux documentation](https://github.com/larpcity/larp/blob/496e1de90d7caca862964ba46108ed923e35ced6/docs/linux.md#L74)

Without an environment or file override, the app keeps the cap from the title settings block, a U32 at offset `0x660`. A cap of zero delegates to the interval last requested by the title. The frame clock's initial requested interval, also used if the title requests zero, is 16,667 microseconds. The app environment reference calls the unset behavior the title's own. [Cap application](https://github.com/larpcity/larp/blob/b4f5949d428947883898a41889495741b4473550/crates/larp-hle/src/settings.rs#L1239-L1279) · [Frame clock](https://github.com/larpcity/larp/blob/b4f5949d428947883898a41889495741b4473550/crates/larp-gpu/src/frame.rs#L57-L123) · [Environment reference](https://github.com/larpcity/larp/blob/b4f5949d428947883898a41889495741b4473550/docs/environment-variables.md#L75)

## Linux options reader

The [candidate commit](https://github.com/cjt42554-crypto/larp/commit/03a3b86d846b84d9c22e25adb4a7067f70efee3a) stacks on [PR #2242](https://github.com/larpcity/larp/pull/2242) at `496e1de9`. It accepts all six caps now exposed by [#6109](https://github.com/larpcity/larp/pull/6109), using the PR's existing precedence. A nonempty environment value wins, then the file choice, then 60. Neither the handling of stream budgets nor Windows packaging changes. The [patch](linux-options-low-caps.patch) includes the launcher, test and Linux guide.

| Input | Original #2242 | With the candidate | Effective target interval after |
| --- | --- | --- | ---: |
| `frame_rate = 15` | Warning, 60 | 15 | 66,666,666 ns |
| `frame_rate = 20` | Warning, 60 | 20 | 50,000,000 ns |
| `frame_rate = 25` | Warning, 60 | 25 | 40,000,000 ns |
| Empty environment and file 25 | Warning, 60 | 25 | 40,000,000 ns |
| Environment 20 and file 40 | 20 | 20 | 50,000,000 ns |
| Missing file | 60 | 60 | 16,666,666 ns |
| File 45 or `default` | Warning, 60 | Warning, 60 | 16,666,666 ns |

All launcher-driven runs still show a fixed cap in F10. This candidate preserves the PR's explicit fallback to 60. Removing that fallback would also change behavior for people who have no saved override, since the application would then keep the title's cap. The original stock Linux launcher and the no-default experiment appear separately in [the excerpt results](results.tsv).

## Launch through the real shell scripts

Use a Linux system with Bash, Rust (edition 2024), Python 3, Git, Bubblewrap and standard tools under `/usr/bin`. A recent Git with `merge-tree --write-tree` is required for the merged case. The clone needs `b4f5949d`, `496e1de9` and, for the optional merged run, `937c33e4`. These commands run inside the kit directory.

```sh
git -C "$REPO" fetch --no-prune --no-tags origin refs/pull/2242/head
bash check-launch.sh "$REPO" > actual.tsv
diff -u launch-results.tsv actual.tsv
bash check-launch.sh "$REPO" --merged > combined.tsv
diff -u launch-results.tsv combined.tsv
```

[The shell harness](check-launch.sh) runs the complete `linux/run.sh --dry-run --no-tail` with the real `common.sh` in an isolated mount, network and PID namespace. The synthetic `umu-run` confirms the command batch exists, then invokes a separate Rust process using the launcher's environment. This child reads a temporary settings file created through the menu change handler. It verifies the saved choice, the displayed value, the lock state, the settings block's effective value and the resulting clock interval. No Proton process, game or user configuration is needed.

[All 40 rows](launch-results.tsv) matched for the PR and for its merge with `937c33e4953e199bf58b0486e19ca21261d26023`. There are 20 cases per arm, including CRLF, duplicate keys, section boundaries, environment and configuration precedence, and a stream budget next to a low cap. The application excerpts in both runs are from `b4f5949d`. These are selected clock intervals. No actual presentation rate was measured.

Applying the regression test alone to the PR produced 37 passes and four expected failures. With the complete patch, all four Linux test scripts passed (250 checks). Five Linux test scripts passed after trial integration with `5a58cdce`, including the extra archive test. Their Linux source files also matched the patched merge with `937c33e4`. Bash syntax and ShellCheck 0.11.0 passed.

## Replay the individual code paths

Use Linux with Bash, Python 3, Git and a Rust compiler supporting edition 2024. Both commits must be present in the local clone.

```sh
python3 run.py --repo /path/to/larp
```

The script uses `git show` to extract the frame-rate row and settings types, the HLE INI parser/writer, saved option initialization, F10 change handler, scalar settings field I/O, queued handover, apply hook and frame clock. It also extracts Linux configuration loading and the frame-rate selection from each launcher revision. The fixture supplies a synthetic settings block, bypasses the window and host subsystems, and uses separate child processes for reloads. It checks the recorded F10 row value and clock interval, with no measured presentation rate. Generated code, synthetic inputs and the witness binary live in one temporary directory that is deleted after the run.

[Recorded results](results.tsv) cover 37 cases including all six live edits and reloads, Linux's implicit override and the same code with that default export removed, and #2242's options and environment precedence. No game files or user settings are used.

AI-assisted.
