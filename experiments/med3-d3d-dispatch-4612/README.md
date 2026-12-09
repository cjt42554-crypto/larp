# Dispatch-varying IEEE mode through Larp's D3D12 translator

Two snapshots translated the same synthetic GFX10 compute programs. We ran every successful program on physical AMD `1002:13c0` and NVIDIA `10de:2d59` through GE-Proton. The readbacks agreed byte for byte between the adapters at each revision. The base ignores explicit IEEE enables for the arithmetic tested here. The numeric MED3 fast-path revision handles the cases where the current control-flow path makes the IEEE bit known. [Issue #4612](https://github.com/larpcity/larp/issues/4612) · [Base `9e67deae`](https://github.com/larpcity/larp/commit/9e67deae61b30935407fdf248085f8a98af71c78) · [Fast-path `d2a832c2`](https://github.com/cjt42554-crypto/larp/commit/d2a832c2823b5bc3e89e78c1a4511b95309e3ef5)

## Readback and translation

Each captured run executed 672 dispatches and returned 32,256 lane rows. Each program and guest wave width used one compute pipeline with 42 dispatches. The ordered f32 operands contain one signaling NaN in the first, middle, or final position, or all finite numbers. The dispatch-uniform fourth root constant loads guest `s3` with `0`, `1`, `2`, `3`, `0x80000000`, and `0x80000001`. The root-echo program verifies the full word as `s3 XOR lane`. All 4,032 root-echo words per run match. The SGPR write requests bit 9 of **guest** `MODE`, selecting its one-bit value from `s3 & 1`. Guest wave32 and wave64 programs both run on the recorded AMD and NVIDIA adapters. The logs report AMD host wave sizes 32–64 and NVIDIA host wave size 32. [Capture hashes and adapter provenance](results/captures.tsv)

| Guest program | IEEE setting intended at MED3 | Lane words differing from the sole-sNaN reference, base → d2 |
| --- | --- | ---: |
| Literal write of 0 | 0 | 0 → 0 / 4,032 |
| Literal write of 1 | 1 | 3,456 → 0 / 4,032 |
| Write from `s3` | `s3 & 1` | 1,728 → 1,728 / 4,032 |
| Join of an IEEE-off and an IEEE-on arm | `s3 & 1` | 1,728 → 1,728 / 4,032 |
| Separate MED3 instruction inside each arm | `s3 & 1` | 1,728 → 0 / 4,032 |
| Loop header reached with IEEE off or on | `s3 & 1` for the returned iteration | 1,728 → 1,728 / 4,032 |

Counts apply to each adapter, pooling the two guest wave widths. The DXIL hashes change only for the literal-on and separate-arm programs at either guest wave width. The literal-on correction changes all signaling-NaN dispatches on d2. The separate-arm case changes the signaling-NaN dispatches only for odd `s3`, including `0x80000001`. Finite controls and even `s3` in the latter program remain bit-identical. In the SGPR-write, merged, and loop shapes, a request to enable IEEE still produces the off-mode arithmetic. An untouched guest program gives the same outputs on both revisions. Its entry IEEE value remains unobserved in this translated test. [Counts and bit-level witnesses](results/arithmetic.tsv) · [Witness rows](results/witnesses.tsv)

For `(7f812345, 3f800000, 40000000)` the known-off result is `3f800000` (+1), and the known-on result is `40000000` (+2). For `(bf800000, 3f800000, 7f812345)` the results are `bf800000` (−1) and `7fc12345` (quiet NaN). The third input wins when a signaling NaN in the first pair is quieted, and the final input is quieted when it is itself signaling. [AMD MED3 and its ordered NaN path](https://docs.amd.com/api/khub/documents/Et~wpu9g~Ffl7d9q0QZ~Og/content#page=178)

Across 13 shapes and two guest wave widths, each revision/adapter pair translated and ran 16 programs. The other 10 report `ShaderError::Unsupported` for `s_getreg_b32`. That includes the entry-read program, the SGPR-read program, and each of the three combined-read shapes. The echoed root scalar and observed arithmetic follow the guest ABI through the translator. The `ieee_bit` column contains the low bit of the supplied root constant. The literal forms write their own constants. The `mode_read` column is empty of register observations, shown as `-`, because these revisions reject every shader in the matrix that reads the bit. Actual hardware MODE register reads across dispatch boundaries are recorded in the separate native RDNA2 experiment. [Native dispatch-boundary MODE experiment](https://github.com/cjt42554-crypto/larp/tree/1f8ffa063919096d013e38dcf1f727fbbe6a1946/experiments/med3-dispatch-4612)

## Restore and audit the captures

The package stores the original translation reports, selected adapter and test log lines, and the sizes and SHA-256 values of the emitted DXIL containers. Every measured arithmetic dispatch returned one uniform word, and each root-echo dispatch conformed to the observed XOR pattern. The compact dispatch TSVs preserve those observed outcomes losslessly. The verifier checks the 42 input rows for every successful program, reconstructs both raw TSVs for each revision with the original column and lane order, checks all four original readback SHA-256 values, and regenerates the arithmetic tables. The program metadata also records the exact archived lowering source, test injection, assembly and generated shader-input hashes. [Pinned sources](results/revisions.tsv) · [Guest program hashes](results/guest-programs.tsv)

```sh
sha256sum -c SHA256SUMS
python3 -B verify.py
python3 -B verify.py --output /path/to/new-restored-captures
```

## Repeat the D3D12 experiment

Use Linux with Python 3, Clang and LLVM tools supporting `gfx1036`, the pinned Rust toolchain with target `x86_64-pc-windows-gnu`, and a working MinGW cross toolchain. Provide a Wine executable and a separate prefix configured with VKD3D-Proton/DXVK. The adapter logs record VKD3D-Proton application version 3.2.0 and DXVK `v3.2-11-ga541938e36e0587-GE-Proton(dirty)`. The recorded drivers are RADV 26.2.4 and NVIDIA 580.178.4. The test checks the actual D3D12 adapter LUID's PCI IDs and software flag before it dispatches. [AMD execution log](results/d2-amd/console.txt) · [NVIDIA execution log](results/d2-nv/console.txt)

Use a Git clone containing both pinned revisions. The build helper archives the selected revision and installs the same test-only Rust fixture through `prepare.py`. The controls are compute programs generated from assembly, with no title assets required.

```sh
python3 -B generate_guest.py /path/to/guest-programs \
  --clang clang-21 --objcopy llvm-objcopy-21 --objdump llvm-objdump-21
bash build.sh /path/to/larp base /path/to/new-base-build
bash build.sh /path/to/larp d2 /path/to/new-d2-build
python3 -B capture.py /path/to/new-d2-build /path/to/guest-programs /path/to/new-run \
  --wine /path/to/wine --prefix /path/to/test-prefix \
  --device amd --icd /path/to/radeon_icd.json --compare-original
```

Repeat with the base build and with `--device nv` plus the NVIDIA Vulkan ICD manifest. Use a new capture directory on every run. The measured host float mask was `LARP_HOST_FLOAT=0`. `--compare-original` asks the replay to match the original translation report, emitted DXIL hashes and bytewise readback on the recorded device. The archived data audit runs on a CPU alone.
