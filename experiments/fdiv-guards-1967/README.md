# FDiv opcode and range proof in PR #1967

The reproduction and candidate patch use the PR's head `11391f3a8f03424e47f8746638732ddbe7ab50c2`. The merge at that commit resolves the heap-index flag conflict. The PR's float analysis and fixtures still encode division of float operands with `Bin::UDiv` (3). Larp's emitter and the DXIL decoder use `Bin::SDiv` (4) for those operands. [PR #1967](https://github.com/larpcity/larp/pull/1967), [existing FDiv analysis on this head](https://github.com/larpcity/larp/blob/11391f3a8f03424e47f8746638732ddbe7ab50c2/crates/larp-shader/src/emit/bitcode.rs#L1208-L1211)

## Observed on the PR head

The diagnostic builds a guarded multiply from the same synthetic inputs for both opcodes. It uses the PR helper functions with an unsigned numerator, or a literal in the boundary case. The positive division test in the PR itself uses a saturated numerator. It records the retained selects after FOLD and asks DXC 1.10 to decode each DXIL container. The second factor is an independent unsigned integer converted to float and can be zero.

| Divisor | `UDiv` selects | `SDiv` selects | Relevant input |
| --- | ---: | ---: | --- |
| `255.0` | 0 | 1 | Finite quotient with nonnegative operands |
| `1e-35` | 1 | 1 | A large unsigned numerator gives `+Inf` |
| `+0.0` | 1 | 1 | A zero numerator gives NaN |
| `-0.0` | 1 | 1 | A normal positive numerator gives `-Inf` |
| `-255.0` | 1 | 1 | A zero numerator gives `0x80000000` |
| `0x417fffff` (the float just below `16.0`) | 0 | 1 | Literal numerator `1.0` |

DXC rejected all six `UDiv` containers with `Invalid record`. All six `SDiv` containers decoded to `fdiv float` and a retained `select i1`. The positive `UDiv` fixture exercises the optimizer's internal match on an invalid float opcode. The equivalent valid `SDiv` fixture retains its guard on this head.

The boundary also shows a numeric issue in the old proof. For divisor `0x417fffff`, the floating-point `log2().floor()` produced `4`. It gave the old analysis a quotient magnitude bound of `2^-4`, although `1.0 / divisor` is `0x3d800001`, one representable value above that bound. In the opposite direction, the literal `0x41800001` is above `16.0`, but `log2().ceil()` still returned `4`, giving a magnitude bound of `16.0`.

## Reproduce

Run this with the pinned commit available in the local Git repository, the workspace's Rust toolchain, and a native DXC executable. The script archives the exact head into a fresh source directory and prints the output directory for the test log and generated disassemblies.

```bash
bash reproduce-pr-fdiv.sh /path/to/larp /path/to/dxc /path/to/output
```

## Candidate patch

[This candidate](https://github.com/cjt42554-crypto/larp/commit/3e1f6591bdce02bb6a0121d90f75a478b916922d) recognizes `Bin::SDiv` on float values and computes constant exponents from the exponent and fraction fields. The candidate intentionally narrows the new numerator cases, so a general saturated numerator keeps its guard. The added positive-sign proof requires a quotient whose nonzero result stays normal. The numerator must be an unsigned integer converted to float, `+0`, or a finite literal of at least one. Its divisor must be a positive normal constant no greater than `1e30`. The separate existing finite bound is still required when a second factor may be zero.

The regression covers valid FDiv with denominators `255.0`, `1e-35`, both signed zeros, `-255.0`, and `f32::MAX`. It also checks exponents for literals directly below and above a power of two. Run the tests from the fresh source directory printed by the integration script.

```bash
checkout=$(bash integrate.sh /path/to/larp /path/to/output)
(
    cd "$checkout"
    cargo test --locked -p larp-shader --lib fdiv_guard_respects_zero_and_exponent_edges
    cargo test --locked -p larp-shader --lib fold_keeps_equal_heap_index_phis_apart_by_kind
)
```

The patched native library suite passed 219 tests with 5 ignored on Rust 1.100.1, including the original legacy-multiply tests and the heap-index kind regression.

## Hardware

The [readback test and commands](GPU.md) compare 270 paired inputs in six processes.
All 810 float word pairs agreed, including both NaN encodings and payloads.
The two guard errors on RADV occur in **both** versions for a divisor of
`-255.0`. The NVIDIA runs passed. A separate driver-dump replay located
the same negative-divisor DXIL by its SHA-256 on each adapter. Both
SPIR-V modules retained the two ordered zero comparisons, the logical OR
and a select with positive zero. This narrows the observation to a case
where the guard reached the backend. It does not establish the cause of
the final sign bit. [Submission receipts](submission.tsv)

For that extra diagnostic, set `VKD3D_SHADER_DUMP_PATH` to a new
`$ROOT/$gpu/dump` directory per card in the replay command, and verify
those two isolated dumps with `python3 check_submission.py "$ROOT"`.
The checker uses `spirv-dis` and the observed DXIL digest. A different
compiler build can change the digest.

The diagnostic IR is synthetic. No production shader frequency, runtime
speedup or in-title effect has been measured. AI-assisted implementation
and testing.

**Cache impact is FULL.** Production `emit/bitcode/opt.rs` is a global translation cache input through `larp_shader::sources()`. [Cache source list at the pinned head](https://github.com/larpcity/larp/blob/11391f3a8f03424e47f8746638732ddbe7ab50c2/crates/larp-shader/src/lib.rs#L88)
