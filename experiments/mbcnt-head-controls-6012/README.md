# Hardware check of the updated #6012 lane test

I retested [3486ca25](https://github.com/larpcity/larp/commit/3486ca253ed3327f658ad30395611f225de38668) against the main revision it merged, [88394f66](https://github.com/larpcity/larp/commit/88394f66440745faeacb5d1747e1f49a07d09629). The Git tree is `c8aa0be312fbadc281080beb72b0c23b309708b0`. It also matches a clean merge of the two parents. The only delta from main is [the test file](https://github.com/larpcity/larp/blob/3486ca253ed3327f658ad30395611f225de38668/crates/larp-shader/src/emit/buffer_tests.rs#L2852-L2898).

## What executed

- In eight alternating process pairs per adapter, the parent failed all eight Radeon low-word checks with 36 instead of 5. The updated head passed all eight on Radeon. Both builds passed all eight on NVIDIA. The unchanged test can return successfully when device creation fails. Separate logging builds reached both dispatches and reported 5 and 7 in three processes per card. [Targeted tests](evidence/focus.tsv) and [two-line logging change](trace-confirmation.patch).
- The six [complete suites](evidence/suites.tsv) differed only in the Radeon result for this test. The table records ignored and target-specific tests separately.
- Windows GNU tests ran on Linux under GE-Proton11-16 and VKD3D-Proton, using a Ryzen 9 9955HX Radeon iGPU on RADV 26.2.4 and an RTX 5060 Laptop on 620.73.4. Each process selected one ICD. Native Windows and actual game execution are outside this check. No application assets are required. AI-assisted.

| Runtime | Parent passed / failed / ignored | Head passed / failed / ignored |
| --- | ---: | ---: |
| Radeon, Rust 1.98.1 Windows GNU | 281 / 4 / 6 | 282 / 3 / 6 |
| NVIDIA, Rust 1.98.1 Windows GNU | 284 / 1 / 6 | 284 / 1 / 6 |
| Linux, Rust 1.100.1 | 218 / 0 / 5 | 218 / 0 / 5 |

## Does the low-word check require a lane index?

The new test [records emitted operations](https://github.com/larpcity/larp/blob/3486ca253ed3327f658ad30395611f225de38668/crates/larp-shader/src/emit/shader.rs#L1586-L1602) and looks for `waveGetLaneIndex`. I checked this marker, the final DXIL data flow and the hardware outputs separately. The [live DXC listing](evidence/ir/live.ll#L66-L84) shows the lane index feeding `UMin(index, 32)`, then an add of five, then the value operand of the raw store. The [collector](control_report.py) follows those SSA values. The two cards produced identical low-shader digests in all four configurations.

| Test-only change | Lane operation recorded | Value stored by final DXIL | Outcome on both cards |
| --- | --- | --- | --- |
| [Live, observation only](evidence/ir/live.ll) | Yes | Lane-based value | Pass, 5 and 7 |
| [Replace low body with a move of 5](evidence/ir/literal.ll) | No | Constant 5 | Assertion fails before dispatch |
| [Same move, omit only the recording assertion](evidence/ir/values.ll) | No | Constant 5 | Pass, 5 and 7 |
| [Append a move of 5 after the live operation](evidence/ir/overwritten.ll) | Yes | Constant 5 | Pass, 5 and 7 |

The replacement confirms that the new assertion can detect a case the output check alone would miss. The deliberately overwritten result illustrates the distinction between a translation trace and the final optimized value. The actual PR body retains the dependency. There is no new translation defect demonstrated by the artificial overwrite. The [eight diagnostic observations](evidence/controls.tsv) cover three distinct DXIL containers validated with DXV. The DXC listing digests use trailing whitespace and final blank lines removed. The byte digests describe the original containers. The added move is the `gfx1036` encoding of `v_mov_b32_e32 v0, 5`, word `0x7e000285`, checked with clang 21.1.8.

## Wave sizes

Both live PR checks request wave32. The separate [64-thread test](mbcnt-width-readback.patch) adds one output per thread and checks physical wave counts and indices, the PSV0 declaration and four translated results. Three process pairs per adapter exercised guest→host 32→32, 64→32 and, on Radeon, 64→64. The unchanged inputs gave 1,920 correct rows. Moving just the selection to the upper half gave exactly 360 mismatches in 1,920 controls. The direct host probe recorded 1,152 lane observations. The five distinct DXIL digests and the four numerical tables match the [earlier trial build](https://github.com/cjt42554-crypto/larp/tree/5ae43428703f9e4930bee15ea477d3a924b9e745/experiments/mbcnt-host-widths-6012/evidence). [Readbacks](evidence/reads.tsv), [lanes](evidence/host.tsv), [DXV receipts](evidence/dxv.tsv), [runs](evidence/runs.tsv).

## Recompute

Use Python 3.12 or newer, GNU tar and Git. The first two commands check the published text artifacts offline. The third also recreates ten Rust test source variants in temporary exports and verifies their hashes against the [six builds](evidence/builds.tsv) and [four controls](evidence/control-builds.tsv). Use a Git clone with both parents and the PR head available locally.

```sh
sha256sum --check --quiet SHA256SUMS
python3 -B verify.py
python3 -B verify.py "$repo"
```

For a fresh run, choose a new output directory, set `repo` to the clone and provide Rust 1.98.1 with the Windows GNU target, an offline Cargo cache, POSIX MinGW tools, Linux `dxc` and `dxv`, Bash and Xvfb. Supply absolute paths in `WAVE_WINE`, `WAVE_PREFIX`, `RADEON_DRIVER`, `NVIDIA_DRIVER`, `DXC` and `DXV`. The prefix must have native D3D12, D3D12Core and DXGI libraries, with the Wine Z drive mapped to the host root. The GPU collectors check these two specific adapter identities and recorded outcomes. Run on comparable hardware or review the new tables independently when a driver or compiler differs. Cloning and running Git checks inside an existing working branch is unnecessary.

```bash
set -euo pipefail
mkdir -p "$out"
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
export CC_x86_64_pc_windows_gnu=x86_64-w64-mingw32-gcc-posix
export CXX_x86_64_pc_windows_gnu=x86_64-w64-mingw32-g++-posix
export AR_x86_64_pc_windows_gnu=x86_64-w64-mingw32-ar
RUSTUP_TOOLCHAIN=1.100.1 python3 -B portable.py "$repo" "$out/linux"
export RUSTUP_TOOLCHAIN=1.98.1
python3 -B build.py "$repo" "$out" main head trace width rows moved > "$out/builds.tsv"
python3 -B build.py "$repo" "$out" live literal values overwritten > "$out/controls.tsv"
for phase in focus widths full parent controls
do
    bash physical.sh "$out" "$out/checks" "$phase"
done
python3 -B collect.py "$out/checks" "$out/replay" --dxv "$DXV"
python3 -B capture.py "$out" "$out/linux" "$out/builds.tsv" "$out/replay"
python3 -B control_report.py "$out/checks" "$out/controls.tsv" "$out/replay"
python3 -B check.py "$out/replay"
```
