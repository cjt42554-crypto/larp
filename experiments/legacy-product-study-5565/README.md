# Positive zero in translated legacy multiplication

I isolated a signed-zero issue while testing the changes proposed in [#5565](https://github.com/larpcity/larp/pull/5565). On the integrated Radeon under RADV, the baseline stored `80000000` for two direct integer conversions followed by `−3 × 0`. The fixture expects `00000000`. The [proposed change](https://github.com/cjt42554-crypto/larp/commit/084b0e792935c0f4d05ec4933d70b29c932ee20f) checks for a negative-zero product only when **both operands are direct i32 or u32 conversions to float**. The reproducer, timing and machine-code observations use authored synthetic data. They do not establish how often this shape occurs in a title.

**Tradeoff.** The correction passed the numerical checks on both GPUs. On the Radeon, a 256-step signed or mixed conversion chain ran about 40.1% slower than the uncorrected baseline and 12.2% faster than guarding both source integers. The independent repeat confirmed those directions. The same correction took about 6% less time than baseline on the RTX for this fixture. This is a correctness alternative to consider separately from any throughput proposal. [Paired timing results](timing/README.md)

## Revisions and boundaries

| Source | What changed | Evidence |
| --- | --- | --- |
| `b4d39f08` | Reconstructed operand-select forms and their host gate with and without cache identity | [Port and cache tests](port/README.md) |
| `b6326a02` | Nine forms including baseline, two-source, product, add-zero and signedness variants | [Source installer](product/stage.py), [strict rows](product/results/strict.tsv), [pair rows](product/results/integer.tsv) |
| `2b581cc9` → `084b0e79` | Exact three-file candidate | [Test delta only](fix/red.patch), [full delta](fix/sign.patch), [291 test names](fix/results/tests.tsv) |
| `83dd1af6` + `084b0e79` | Clean trial tree `05329f8a` after the GFX10, IR and shader metadata changes | [16 focused runs](recheck/focus.tsv), [source receipts](recheck/builds.tsv) |

The open PR at `c49eacc0` includes the earlier stack. The port is an experimental reconstruction on a different base. I did not modify that PR. [Earlier measurements on the historical commits](https://github.com/cjt42554-crypto/larp/tree/776efe6a8e9751b02ef18778af9dd44507755760/experiments/legacy-multiply-5565) are separate from these results.

The [operand-select control keeping the final positive-zero test](port/guarded.patch) passed 47/47 strict cases with the measured Radeon profile, but had three errors when the translator was forced to a 32-lane profile on that same adapter. The direct control without that last select had five errors per run on the actual profile. Its two additional failures involved inline constants. Results repeated in three processes per profile. If retaining a host gate, the gate needs to participate in both the shader disk key and warm translation identity. In [the cache experiment](port/results/cache.tsv), omitting the host policy led to 8 incorrect payload selections in 28 accesses. Including it led to 0 in 28. This is a synthetic cache-identity check with a fixed shader key. The narrow product correction itself introduces no host flag.

## Why this predicate

- The magnitude of a converted nonzero 32-bit integer is at least 1. The largest unsigned input may round up to 2³². Even its square is finite in binary32. A product of two such conversions is therefore zero or a finite normal number with magnitude at least 1.
- On the existing separate product, the guard tests the integer representation against `0x80000000`. It leaves every other word unchanged. Early constant exits and the general floating path remain in place. The proof does not extend to arbitrary float inputs, where NaNs, infinities, subnormals and flush behavior matter.
- A second rounding step after multiplication matters for the MAC and MAD fixtures. With `4095 × 4099 − 16785404`, the separately rounded product gives a final zero. A fused result gives one. [Exact arithmetic oracle](fix/accumulated.py) · [GFX1010 instruction encodings](fix/results/accum/encoding.tsv)

## Observations

The host was Linux under GE-Proton11-16 and VKD3D-Proton, using a Ryzen 9 9955HX Radeon iGPU (`1002:13c0`, RADV 26.2.4) and an RTX 5060 Laptop (`10de:2d59`, 620.73.4). The Windows GNU Rust builds used 1.98.1. Each physical process selected one ICD. Forced configurations change translation on the same device. No native Windows, WARP or game run is represented. The GFX10 instructions were translated to DXIL for these tests.

| Study | Recorded coverage | Interpretation |
| --- | ---: | --- |
| Nine variants | 5,076 strict observations and 508,032 converted pairs | Adding floating zero and using the MAD form left the Radeon sign errors. Product-bit and source guards corrected the sampled cases. |
| Exact baseline and patch | 1,128 strict observations and 112,896 converted pairs | The candidate had zero mismatches. [Only the original failed](fix/results/mismatches.tsv). |
| MAC and MAD | 288 saved readbacks, 7 distinct containers, 2,064,384 output words | Original had 1,872 negative-zero differences. The candidate had zero. Every trial retained separate multiplication and addition. [Readbacks](fix/results/accum/observations.tsv) |
| Untimed Radeon backend check | 1,920 pipeline instances, 129 program keys | [Counts](isa/results/counts.tsv), [mnemonics](isa/results/mnemonics.tsv) and [identity checks](isa/results/observations.tsv) |
| Paired timing | 112 runs per acquisition, 2 acquisitions | 430,080 timed pairs and 6,720 case digests per acquisition. [Repeat audit](timing/repeat.py) |

In the original full-suite comparison, Radeon changed from 281 passed / 4 failed / 6 ignored to 282 / 3 / 6. NVIDIA stayed at 284 / 1 / 6. The [remaining failures](fix/results/suites.tsv) were the quotient reference on both devices and the lane-count and point-boundary tests on Radeon. Only the legacy-zero test changed. On the later `83dd1af6` trial, Radeon failed the original 4/4 and passed the patched 4/4. Both NVIDIA builds passed 4/4. The failure at `LARP_HOST_FLOAT=0` was the same signed zero.

### What the Radeon emitted

For the pure dependent multiply fixture the base already used `v_mul_legacy_f32`. The direct control produced the same instruction sequence there. For a 256-stage signed-to-float chain the baseline, add-zero and MAD controls each used 256 `v_mul_f32` instructions and 1,304 instructions overall. The earlier source guard used 2,071 instructions, including 257 `v_min_u32` operations. The candidate used 1,817 instructions, 256 integer equality checks and 257 conditional masks, with one `v_min_u32` remaining. These totals include harness code. Eighteen prototype/candidate DXIL byte differences had identical DXC listings. The separate RADV traces confirmed the corresponding machine-code sequences. This evidence applies to these encodings and driver, and gives no NVIDIA machine-code result.

## Verification

From this directory, the first two commands need Python 3.12+, Bash and GNU coreutils. They check the published files, reconstruct the expected integer cases and both timing acquisitions, and check the trace identities and full test sets. They make no device calls.

```bash
set -euo pipefail
sha256sum --check --quiet SHA256SUMS
python3 -B verify.py
```

To check the source overlays, use a Git clone containing the four source revisions and the fork correction, with blobs available for offline export. Supply clang 21 with the AMDGPU assembler. The first command checks [all 19 original build inputs](inputs.tsv), the committed diff and both guest widths. The second checks the two later trial builds.

```bash
python3 -B verify_inputs.py "$repo" clang-21
python3 -B recheck/verify.py "$repo"
```

### New captures

Use a fresh absolute output directory with room for multiple temporary exports. Supply Rust 1.98.1, its `x86_64-pc-windows-gnu` target, the offline dependency cache, POSIX MinGW, GNU tar, jq, Xvfb, clang 21, DXC and DXV. Export absolute paths for `LEGACY_WINE`, `LEGACY_PREFIX` (disposable prefix with VKD3D-Proton and DXGI), `CHECK_PREFIX` (separate device-free prefix), `CHECK_DXC`, `CHECK_DXV`, `RADEON_DRIVER` and `NVIDIA_DRIVER`. The Wine Z drive maps to the host root. Hardware and driver checks are specific to the recorded devices. See the [separate setup for the five initial port and cache arms](port/README.md).

```bash
set -euo pipefail
export RUSTUP_TOOLCHAIN=1.98.1 CARGO_NET_OFFLINE=true
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc-posix
export CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS='-Clink-arg=-static -Clink-arg=-luuid'
export CC_x86_64_pc_windows_gnu=x86_64-w64-mingw32-gcc-posix
export CXX_x86_64_pc_windows_gnu=x86_64-w64-mingw32-g++-posix
export AR_x86_64_pc_windows_gnu=x86_64-w64-mingw32-ar
for phase in prepare build emit readback suites trace time
do
    bash reproduce.sh "$phase" "$repo" "$out"
done
mkdir "$out/newer"
python3 -B recheck/build.py "$repo" "$out/newer" mainline signed >"$out/newer/inputs.tsv"
bash recheck/physical.sh "$out/newer"
python3 -B recheck/verify.py collect "$out/newer" "$out/newer/inputs.tsv" "$out/newer"
```

The trace phase is an untimed diagnostic. Run timing on otherwise idle adapters. The second acquisition used rebuilt binaries and a complete replacement of the final series after another test briefly overlapped an earlier attempt. All data for the replaced series are excluded. The published material contains source, synthetic inputs, normalized observations and timing columns. It omits game data, executable builds and raw process logs. AI-assisted. Cache: FULL for the emitter change.
