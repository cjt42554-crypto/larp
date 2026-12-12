# Sampler list lock test under Wine

This reproduces the sampler-list test from LarpCity main at `75d6c439d1cd11e3d6c8bf1c65a15d0207298c8f`. The patch changes the test to close the writer handle after the append. The reader still checks for all 201 entries in order. The sampler-list implementation stays unchanged. [Test and source](https://github.com/larpcity/larp/blob/75d6c439d1cd11e3d6c8bf1c65a15d0207298c8f/crates/larp-gpu/src/pipeline/samplers/list.rs#L402-L442)

Rust 1.100.1 calls Win32 `UnlockFile` twice and accepts `ERROR_NOT_LOCKED` on the second call. On the tested Wine build, the first call released the lock and the second returned 33 even with no competing reader. In the separate process test, the original reader received all 201 entries after the original writer finished. The original native Windows CI passed the same unit test. [Rust implementation](https://github.com/rust-lang/rust/blob/20ddd01716a87c0fcf06ae4752d85a4abc15bcdf/library/std/src/sys/fs/windows.rs#L486-L498) · [Wine implementation](https://github.com/wine-mirror/wine/blob/wine-11.0/server/fd.c#L1442-L1457) · [Native Windows job](https://github.com/larpcity/larp/actions/runs/48724167142/job/149777593859)

## Run

Use Python 3, Git, Rust 1.100.1, and a local LarpCity clone containing the pinned commit. The replay reads the sources with `git show`, checks the sampler-list hash, applies the patch to a temporary copy and removes the temporary binaries when it exits. It uses local synthetic files and does not need a game, GPU or Cargo dependencies.

```sh
python3 replay.py --repo /path/to/larp
```

On Linux this runs the 12 original and 12 patched sampler-list tests, plus a parent/child handoff using the original write and read functions. A native Windows run also splits the two Win32 unlock calls to display both results.

Windows GNU cross-compilation requires the Rust `x86_64-pc-windows-gnu` target and a MinGW linker. The optional `--linker` selects its path.

```sh
python3 replay.py --repo /path/to/larp --windows-gnu
```

To run the Windows GNU fixtures under Wine, pass `--wine /path/to/wine` in addition to `--windows-gnu`, with `WINEPREFIX` pointing to an initialized disposable prefix. The script reuses that prefix. An existing headless launcher may be passed in place of the Wine executable.

## Results

[Linux replay](replay-linux.tsv) and [Windows GNU compile check](replay-windows-gnu.tsv) were run from this package. The [earlier Wine observations](prior-wine-observations.tsv) came from the same sampler-list source under the stage-specific probes that this package consolidates. [Running the same consolidated package under Wine](replay-wine.tsv) reproduced the single baseline failure, all twelve candidate passes, the two-process readback and all four second-unlock results.
