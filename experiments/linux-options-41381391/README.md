# Linux launcher at 41381391

The [PR #2242](https://github.com/larpcity/larp/pull/2242) revision was `413813911a947c0f4b7dd32088111079538eb5ee`. Its parent, `67b7e005`, includes [the frame-generator change from #2243](https://github.com/larpcity/larp/commit/145c1169). The four earlier failures now export 15, 20, 25 and 25 respectively, each without a frame-rate warning. The entire [14-case regression](results/cap-regression.tsv) matches the [earlier candidate](https://github.com/cjt42554-crypto/larp/commit/03a3b86d846b84d9c22e25adb4a7067f70efee3a).

| Check | Observed behavior |
| --- | --- |
| File values 15, 20, 25, 30, 40 and 60 | Each reaches the child unchanged |
| Missing, commented or blank file value | Falls back to 60 without a warning |
| Invalid file value with no nonempty environment override | Warns and falls back to 60 |
| Caller environment, then `linux.env`, then file | Caller wins, including an explicit empty value that clears the configured override. An empty resolved override falls through to the file |
| Invalid nonempty environment value | Passed through to the child. The launcher validates the file's value |
| File budget 1, 1048575 and 1048576 | Exactly one budget argument reaches the child |
| File budget 1048577, 9999999, 10000000, a 64-bit overflow value or 256 digits | Exactly one budget warning and zero budget arguments. The launch continues |
| Blank or `default` file budget | Zero budget arguments and zero budget warnings |
| Explicit `--stream-budget 1800` or `--stream-budget=1800` | Exactly the caller's one argument, including when the file is invalid. An invalid file still warns |
| Synthetic NVIDIA with DLSSG present | A cap of 25 and budget of 1048576 coexist with automatic `2x` and an unset generator. An explicit `fsr` generator or `4x` multiplier survives |
| Synthetic NVIDIA with no DLSSG | Both frame-generation variables stay unset |

All 31 [additional launcher scenarios](results/launch-matrix.tsv), all six Linux test scripts, Bash syntax, LF checks and ShellCheck 0.11.0 passed. The additional scenarios inspect the environment and generated batch received by a stub `umu-run`. The launcher behavior is verified. GPU backend selection and rendered frame rates remain outside this test.

## Replay

The local Git clone must contain the pinned commit. Run on Linux with Git, Bash, Bubblewrap, ShellCheck and the standard utilities listed in `run-isolated-linux-tests.sh`. Bubblewrap requires permissions to create isolated namespaces. Each run uses a new temporary home and empty local files in place of the launcher dependencies. No game, driver or proprietary files are needed.

```bash
sha256sum --check SHA256SUMS
bash replay.sh /path/to/larp replay
```

The command runs the pinned Linux test scripts and checks the two resulting tables against the references. The stock suite output is written to `replay/tests.log` locally. No production changes. Shader cache impact NONE. AI-assisted testing.
