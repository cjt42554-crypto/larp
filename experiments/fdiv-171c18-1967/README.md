# FDiv retest on #1967 at 171c18a7

[Author update](https://github.com/larpcity/larp/commit/171c18a73e37a02b61beda09af0293691e294de1)
· [Original controls](https://github.com/cjt42554-crypto/larp/tree/dfab33dc793326c978a9a540449a1e818f70f461/experiments/fdiv-guards-1967)

The updated matcher recognizes the valid f32 divide and removes the zero
guard on the positive `/255` fixture. The updated Linux shader library
passed 220 tests with five ignored. All ten valid DXIL fixtures matched
the earlier proposed correction byte for byte. The new implementation
and tests are the PR author's own work.

## Two comparisons

- `update` compares the exact old head `11391f3a` with the author's
  `171c18a7`. All 270 hardware input pairs agreed on the 810 float
  words. The unchanged guard for a negative divisor failed on RADV.
  [Per-run counts](evidence/runs.tsv) · [Word values](evidence/cases.tsv)
- `source-zero` uses `171c18a7` on both sides. Only the diagnostic
  for `q = float(uint_x) / -255.0` and `r = float(uint_y)` changes.
  The control checks `x == 0 || y == 0` before selecting positive zero
  or `q*r`. The running shader's quotient and unguarded product still
  go to separate output words. The test also checks a shader-written
  marker. [Per-run counts](evidence/alt-runs.tsv) ·
  [Word values](evidence/alt-cases.tsv)

| Per process, three runs per adapter | RADV guard errors | NVIDIA guard errors |
| --- | ---: | ---: |
| Old head | 2 | 0 |
| Author update | 2 | 0 |
| Author update with the synthetic integer predicate | 0 | 0 |

For `(x,y) = (0,1)` and `(1,0)`, both unmodified paths returned
`0x80000000` on RADV. The integer test changed those two guarded
outputs per process to `0x00000000`. No other words changed. The
original and updated negative-divisor DXIL SHA-256 is
`4df1840e4410de4d16a718dd0671f1f2cec590229a93a4ab4b30756e2520d052`.
The [original dumps](https://github.com/cjt42554-crypto/larp/blob/dfab33dc793326c978a9a540449a1e818f70f461/experiments/fdiv-guards-1967/submission.tsv)
retained both comparisons and the final select.

Every nonzero u32 converts to a finite positive normal f32, and dividing
any such converted value by −255 keeps it finite and normal. Only in
this restricted graph does the control replace floating-point comparisons.
The evidence gives no justification for dropping guards generally or
changing the semantics of subnormals and NaNs. The alternate fixture is a
diagnostic. No production edit, title data or claim about a driver root
cause is included. AI-assisted.

## Replay

Use a local clone containing both heads, Rust 1.100.1, Windows GNU linker,
DXC/DXV 1.10, Python 3, jq, Xvfb, and a dedicated GE-Proton11-16 prefix
with VKD3D-Proton. The tested hardware is AMD 1002:13c0 RADV 26.2.4
and NVIDIA RTX 5060 Laptop 10de:2d59 with driver 620.73.04.

```bash
export LARP_REPO=/path/to/larp FDIV_BUILD_OUTPUT=/path/to/fresh-output
export DXC=/path/to/dxc DXV=/path/to/dxv
export FDIV_PREFIX=/path/to/test-prefix FDIV_WINE=/path/to/wine
bash build.sh update
bash build.sh source-zero
bash run.sh
python3 -B check_results.py evidence
```

The hardware test deliberately reports a failure when either arm
violates a guard or an A/B word differs. The replay retains all six
failed RADV processes across both comparisons. The final script
independently checks that the recorded differences are confined to
the expected two words per process, and that all other data agree.
It exits unsuccessfully if those observations differ, including if
a newer driver no longer reproduces the issue.
