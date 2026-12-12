# Exact point-sample index and normalized-center rounding

The signed-high formulation used by the four `point-imul/editor.py`
variants computes `floor(u*n + 1/512)` for every finite binary32
`|u| <= 10` and integer `1 <= n <= 16384`, provided the extracted
DXIL word is the high word of the **signed** product. The direct
division and reciprocal multiply can produce different binary32
coordinates. Both preserve the integer tap in the round-to-nearest
CPU models below. The out-of-range coordinate retains the existing
biased fallback, whose own tap guarantee differs from the in-range one.

## Integer encoding

Let `b` be the input word. For a normal binary32 with biased exponent
`e` and signed significand `M`, `u = M·2^(e−150)`. The guard compares
`b & 0x7fffffff` with the bits of 10.0, and unsigned `n−1` with
16383. The bitfield forms give these identities.

```text
Bfi(23, 7, b, 0x40000000)
    = ((b << 7) & 0x3fffff80) | 0x40000000
    = ((b & 0x007fffff) | 0x00800000) << 7
Ubfe(8, 23, b)
    = (b >> 23) & 255
    = (b & 0x7fffffff) >> 23
```

The insertion uses bits 7–29 and leaves the hidden bit at position 30.
`(packed ^ sign) - sign` applies the sign in two's complement. Applying
the sign before shifting by seven gives the same word. The largest
factor magnitude is `2^31 − 128` and `n << 14 <= 2^28`. Both factors
fit signed i32. For `130−e <= 31`, the actual integer operations give

```text
high  = floor((M * 2^7) * (n * 2^14) / 2^32)
      = floor(M*n / 2^11)
fixed = high AShr (130 - e)
      = floor(M*n / 2^(141-e))
      = floor(u*n*512)
cell  = (fixed + 1) AShr 9
      = floor(u*n + 1/512)
```

Each arithmetic shift is floor division by a power of two, including
for negative words. The inner floor drops a fraction smaller than
one, which cannot cross any of the outer floor's integer boundaries.
The nearest-even n.8 tap crosses into integer `k` at `k − 1/512`,
because the upper grid numerator `256k` is even at that tie.
For `e <= 98`, such that the shift clamps to 31, the true product
has magnitude below `2^-14`. The high word shifted by 31 gives 0 or
−1, so the tap is zero. This also covers both signed zeros and every
subnormal, even though the encoding inserts a hidden bit there.
The unsigned clamp keeps the emitted shift legal even in the unselected
branch of the input guard.

The editor calls `dx.op.binaryWithTwoOuts.i32` with opcode 41 and
extracts field 0 of `dx.types.twoi32`. The CPU model assigns that field
the signed high word. These values discriminate the output fields
and signedness in a numeric GPU readback.

| Input word | Dimension | Signed high | Low | Required tap | Tap using unsigned high |
| --- | ---: | --- | --- | ---: | ---: |
| `0x3f800000` (+1) | 1 | `0x00001000` | `0x00000000` | 1 | 1 |
| `0xbf800000` (−1) | 1 | `0xfffff000` | `0x00000000` | −1 | 3 |
| `0xbe000000` (−0.125) | 3 | `0xffffd000` | `0x00000000` | −1 | 1 |

For a sampled output, the dimension-3 case with wrap addressing
gives texel 2. The low-word and unsigned-high mutations give texels
0 and 1 respectively, so each can be distinguished with three texels.
## Re-encoding the cell as a coordinate

Write `a = cell + 0.5` and let `RN` be binary32 round-to-nearest,
ties to even. The integer cell has magnitude at most 163840. Both its
conversion to float and the addition of 0.5 are exact, as is the
dimension's conversion in the guarded range. The reciprocal
and both center results are normal. The smallest possible normalized
center magnitude is `2^-15`. The guard constrains the input, and
an input of +10 can map to a center above +10.

| Variant | Bit construction | In-range coordinate | Main verification dependency |
| --- | --- | --- | --- |
| `imul` | Mask, hidden bit, sign, shift | `RN(a/n)` | Signed high field and division behavior |
| `insert` | `Bfi(23,7)`, `Ubfe(8,23)` | `RN(a/n)` | The same high field and the bitfield operand order |
| `recip` | `Bfi(23,7)`, `Ubfe(8,23)` | `RN(a * RN(1/n))` | Bitfield operand order and reciprocal behavior |
| `plainbits` | Shift, mask, hidden bit | `RN(a * RN(1/n))` | The same high field and reciprocal behavior |

For the direct quotient the coordinate magnitude is at most 10.5,
so its half-ULP is at most `2^-21`. The reconstructed texel error
`|n*coordinate − a|` is at most `1/128`. The reciprocal variant
adds at most `|a|·2^-24` in texel units from rounding the reciprocal.
Its total error is below 0.017579 texels. An additional binary32
multiply by the original length contributes at most another `1/128`.
For a model with nearest-even quantization to a 1/256-texel grid,
quantization contributes at most `1/512` more. The total remains below
0.028 texels, compared with the half-texel distance to a floor boundary.
Consequently both direct floor and the modeled `n.8` grid followed by
floor keep the chosen tap. Real sampler behavior requires readback.

The two coordinates differ by at most one adjacent binary32 step in
this model. Before final rounding the reciprocal perturbs the exact
quotient by at most `2^-24` in relative terms. Two successive rounding
midpoints are farther apart than `2^-24` times the upper midpoint.
Within a binade the midpoint gap is one ULP. At a binade boundary
`P` let `g = P * 2^-24` be the smaller ULP. The midpoint gap is
`1.5*g` and the upper midpoint is `P + g`, so the same inequality
holds across the boundary.

The input `n=3, u=0.75` selects cell 2. The quotient is
`0x3f555555` and the reciprocal product is `0x3f555556`. For `u=-0.75`
the outputs have the corresponding negative signs and both select
cell −3. The coordinates need an exact-bit check to expose this
difference. An ordinary point-tap readback should agree.

## Fallback and exceptional inputs

In the IEEE model, the division variants use `RN(u + RN(B/D))`. The
reciprocal variants use `RN(u + RN(B * RN(1/D)))`, where `B=2^-9`
and `D=RN(n)` denotes the unsigned dimension converted to
binary32. For every positive u32 dimension, `D` is between 1 and
`2^32`. Both reciprocal scales are normal. Round-to-nearest commutes
with the power-of-two scale, including its ties, so the fallback bias
has identical bits under this model. The result is also bit-identical
for finite input coordinates. A subnormal coordinate is too small to
change that bias. Even the closest nonzero cancellation around the
smallest bias `2^-41` has magnitude at least `2^-65`.

For dimension zero both biases are +infinity under the IEEE division
model. With that bias, finite inputs and +infinity give +infinity,
and −infinity gives NaN. NaN inputs test the result class. Payloads
and the accuracy or special-value behavior of device reciprocals and
division remain separate checks. Dimension zero is a CPU-model case.

The existing fallback can select a different tap outside the guarded
domain. These examples show the coordinates and integer indices
before addressing in two explicit CPU models.

| Input word | Dimension | Exact biased tap | Returned word | Host floor | Host nearest-even n.8, then floor |
| --- | ---: | ---: | --- | ---: | ---: |
| `0x3f7ffffe` | 16385 | 16384 | `0x3f800000` | 16385 | 16385 |
| `0x412ffd55` | 3 | 32 | `0x41300000` | 33 | 33 |
| `0xc13002ab` | 3 | −34 | `0xc1300000` | −33 | −33 |
| `0x412ffc00` | 3 | 32 | `0x412ffeab` | 32 | 33 |

In the second and third rows the fallback addition rounds to ±11
across the exact tap boundary. In the last row, applying another
nearest-even grid step after bias shifts the boundary for that
particular model. These examples describe the existing fallback.

## Reproduction

```sh
python3 proof.py
```

[proof.py](proof.py) models binary32 rounding with integer division
and exact tie handling. A separate nearest-even grid oracle agrees
with the exact biased floor. The run recorded in [results.txt](results.txt)
checks 783,966 index and bitfield evaluations across every valid
dimension, 1,703,976 center pairs, and fallback samples for 36,391
dimensions. Center bit patterns differed in 304,741 pairs. All
in-range taps agreed in the stated CPU models.

Real-device cases with the highest diagnostic value are the signed
product sentinels above, both signs around the zero-cell boundary
`−1/(512*n)`, the binary32 neighbors on both sides of ±10, dimensions
16383 and 16384, and the one-ULP center pair for dimension 3.
For bitfield coverage with nonzero mantissa bits, dimension 5 with
adjacent inputs `0x40d99666` and `0x40d99667` requires taps 33 and 34.
The out-of-range rows with dimension 3 can use a three-texel wrapped
fixture so the adjacent taps address different texels. DXIL validation,
driver lowering and device readback are pending here.

The reviewed editor has SHA-256
`c8578059070de303b4f0fa60b0f9b08a4a34a956f779ea3ce5f07658316d0878`.
The exact `rounded_point_coordinate` source slice that it transforms
has SHA-256
`70fab6082ac0b68969af0eba148e6386c648fbfc7eaa3c9489fd14bbc361f8d6`.
