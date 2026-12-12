# Fresh launcher records on PR 2242

The [current launcher change](https://github.com/larpcity/larp/commit/616aa6e0f7ba21c7709d7ad220ba4884df6b913c) passed 42 options.ini checks. The older `496e1de9` launcher with the current tests reproduced [the seven expected failures](old-failures.txt). The additional issue is limited to test isolation.

The file-only 25 FPS launch is immediately followed by another 25 FPS launch with `LARP_FRAME_RATE` explicitly empty. They share the same output files. If the second launch returns before reaching the stub, the previous frame rate can satisfy the assertion. Commands in pipelines or subshells can also return nonzero without changing the parent test's status.

The [test-only fix](https://github.com/cjt42554-crypto/larp/commit/829dbe81042a31e4e8f4e1f521ba333e4f8c3b1d) clears both files before each invocation, checks the launcher status and verifies both records were written. A failure recorded in the temporary test directory survives a subshell or pipeline. No production launcher behavior changes. Shader cache impact NONE. AI-assisted testing.

## Controlled failures

Each of seven isolated interventions emitted one independent receipt to file descriptor 9. The two clean runs emitted none. [All checks and results](matrix.tsv)

| Injected behavior on just one invocation | Original test | With the fix |
| --- | --- | --- |
| Explicit empty cap exits 23 before launch | Passed | Rejected |
| Explicit empty cap exits 0 without launching | Passed | Rejected |
| Stub omits the frame-rate record | Passed | Rejected |
| Stub omits the argument record | Passed | Rejected |
| Stub writes both records, then its wrapper exits 25 | Passed | Rejected |
| Zero-budget case exits before launch inside an argument-count pipeline | Passed | Rejected |
| Explicit empty cap incorrectly exports 30 | Rejected | Rejected |
| No intervention | 42 passed | 42 passed |

The two unmodified runs and both sides of the wrong-value control show that the existing value assertions still run. A final failure can coexist with 42 passing value assertions because it also checks completion of the launches. All six Linux shell suites, Bash syntax checks and ShellCheck 0.11.0 passed on the clean head and the patched test under Bubblewrap. All launchers, fake executables and options in this experiment are disposable. No title process or user profile is involved.

## Run locally

Use a checkout containing `616aa6e0f7ba21c7709d7ad220ba4884df6b913c` and `496e1de90d7caca862964ba46108ed923e35ced6`. The host needs Python 3, Git, Bash, ShellCheck, coreutils, Bubblewrap and permission to create isolated namespaces. Use a new output directory outside the source repo.

```bash
sha256sum -c --quiet SHA256SUMS
python3 -B replay.py /path/to/larp output
diff -u old-failures.txt output/old-failures.txt
diff -u matrix.tsv output/matrix.tsv
bash run-isolated-linux-tests.sh output/head
bash run-isolated-linux-tests.sh output/fresh
```
