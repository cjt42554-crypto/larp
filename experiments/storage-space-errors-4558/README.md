# Persistent storage requests after #5129

The two source revisions differ only in `crates/larp-hle/src/modules/storage.rs`. Both use the same test-only caller for the public persistent storage provider and the normal XAsync functions. Tests ran under Windows GNU x64 Rust 1.99.1 and GE-Proton11-16. All inputs come from a temporary directory containing 100 bytes. The prompt is a capacity query and does not allocate the requested number of bytes. [Main snapshot](https://github.com/larpcity/larp/commit/0a93702869775e57763c301e985c39ba583f7307) · [Tested #4558 head](https://github.com/cjt42554-crypto/larp/commit/470a67e0aa6c92e83005e29880ba393c25469e09) · [Usage error handling in #5129](https://github.com/larpcity/larp/pull/5129)

| Case | Main | Candidate |
| --- | --- | --- |
| 1 MiB title quota, 100 bytes in use | Requesting the remaining 1,048,476 bytes succeeds. One byte more returns E_ABORT. | Same |
| Missing root, or nested directory opened to deny sharing | Direct query returns E_FAIL and leaves the output untouched. Async prompt starts successfully, then completion and result return E_FAIL. | Same |
| Valid request within the title quota but beyond the actual host volume capacity | Async start, completion and result all return S_OK. | Start returns S_OK. Completion and result return E_ABORT. |

The provider's available byte count matches an independent `GetDiskFreeSpaceExW` query. The candidate's normal workspace HLE suite passed 502 tests with eight ignored. Running the additional ABI probe on its own adds a passing eighth storage test; all fourteen XAsync tests also pass. The same probe fails the host-capacity assertion on the main parent. [Recorded calls](provider-results.tsv) · [Exact source and local PE hashes](source-manifest.tsv)

To reproduce, extract the chosen revision into a clean scratch folder and run `python prepare.py /path/to/folder` from this package. In that folder run `cargo test --locked -p larp-hle --lib modules::storage:: -- --test-threads=1 --nocapture` on a Windows target. The provider regression uses a temporary synthetic title and compares the OS and provider counts on that run. The exact free-space numbers depend on the volume. [Test caller](provider-regression.rs)
