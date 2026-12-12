# Alt+Enter during an F10 reset confirmation

On both the title window and the presenter window the host switches display mode once. On v1.3.1 and the tested main revisions, the menu simultaneously accepts the reset. The fixture writes a non-default gamma of 11 to an isolated file through the settings menu, arms a Display tab reset with F, sends Alt+Enter and verifies both the menu choice and the parsed file on disk. A reset writes `default` to that file.

| Source | Gamma after Alt+Enter on title | Gamma on presenter | A fresh Enter or controller A |
| --- | --- | --- | --- |
| v1.3.1 `01a59134` | default | default | resets |
| main `729e24ee` and `da861bfd` | default | default | resets |
| [Menu fix `d732de18`](https://github.com/cjt42554-crypto/larp/commit/d732de1885540596384e8f10ed0019e8e736c63c) | 11 | 11 | resets |
| [Draft #5382](https://github.com/larpcity/larp/pull/5382) `6b9cf2b7` merged with `729e24ee` | default | 11 | resets |
| Menu fix merged with the draft | 11 | 11 | resets |

[Tabulated outcomes](outcomes.tsv) include late input samples, losing focus and a concurrent controller press. The final two revisions there are Git **trees** from trial merges. The first four are commits. Only the first four outcome columns after the window name concern persisted settings. The other columns track the prompt, with `already-confirmed` indicating that the reset happened before that observation. A subsequent press of plain Enter and a pad A press each get their own armed confirmation with gamma set to 11.

## Reproduce from source

Use a Linux test host with Bash, Git, Python 3, GNU tools, jq, ripgrep, Xvfb, Xauthority, xdpyinfo, MinGW-w64 POSIX, Wine and DXC. The recorded runs used Rust 1.100.1 with Windows GNU std, Wine 11.0 Staging (GE-Proton11-16) and a private Xvfb desktop. Cargo uses its offline cache of the locked workspace dependencies. Supply a LARP checkout containing the commits to exercise. The fix is on the fork under `fix/f10-alt-enter`.

```sh
export F10_RUST_TOOLCHAIN=/path/to/rust-1.100.1
export F10_MINGW_BIN=/path/to/mingw/bin
export F10_WINE=/path/to/wine
export DXC=/path/to/dxc
export LARP_SOURCE=/path/to/larp
base=729e24ee4269c150f6ce47afa50681c5b5a286a6
fix=d732de1885540596384e8f10ed0019e8e736c63c
draft=6b9cf2b7816a04e7fa8c9e7df006426efec61a0b

bash replay.sh --source "$LARP_SOURCE" --ref "$base" --expect baseline --out before.log
bash replay.sh --source "$LARP_SOURCE" --ref "$fix" --expect safe --withhold-enter-release --out after.log
python3 summary.py before.log
python3 summary.py after.log
```

To repeat the trial merges using Git with `merge-tree --write-tree` support, fetch the PR head in the local repository first and verify that it matches the pinned draft. If the draft has moved, use the pinned revision from local history.

```sh
first=$(git -C "$LARP_SOURCE" merge-tree --write-tree "$base" "$draft")
second=$(git -C "$LARP_SOURCE" merge-tree --write-tree "$fix" "$draft")
bash replay.sh --source "$LARP_SOURCE" --ref "$first" --expect mixed --out draft.log
bash replay.sh --source "$LARP_SOURCE" --ref "$second" --expect safe --out both.log
```

## What the fixture checks

The script exports the requested source into a temporary directory. It makes the actual window procedures and typed menu state visible to an isolated library test. It uses a private Wine prefix, a fresh temporary home, and two real Win32 windows under Xvfb. The title, renderer, real user files and a physical controller are unnecessary. The flags that start with `LARP_FOCUS_` are private to this test. The fixture uses pad controls, leaves the IME attached and selects the new F10 layout. Run through the wrapper on a test host.

The raw keyboard mask can legitimately contain Confirm even when the menu correctly suppresses the keyboard action. The assertions inspect the menu’s reset prompt and the saved choice after dispatch. Checks cover a repeated key, releasing Alt before Enter, a first sample after Alt is already up, a background poll, returning to the foreground with Enter held, and pad A in the same poll as the chord. The optional withheld event simulates losing an Enter release message while the physical key goes up. The negative control `python3 check-run.py before.log --expect safe` must fail on the initial title observation. Each run writes a new result file and refuses to overwrite it. Only the aggregate table is included here.

The fixture exercises the Win32 and HLE paths on Wine. It leaves native Windows UI, real gameplay and a fully released and re-pressed Enter between two polls unmeasured. The code reserves Alt+Enter for window switching whenever the menu samples the chord. The change does not filter the raw key stream used for rebinding.
