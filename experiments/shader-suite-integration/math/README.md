# The 16-bit point-coordinate remainder

For finite binary32 `|u| <= 10` and integer `1 <= n <= 16384`, the reuse helper selects `floor(u*n + 1/512)`. In the nearest-even n.8 model, the transition into cell `K` is at `K − 1/512`, where the even grid numerator `256K` wins the tie. The helper is exact with either a fused nearest-even multiply-add or two separate nearest-even operations. The corrected center matches the signed-high `plainbits` helper with the same reciprocal and final multiply.

## Why the candidate can only overshoot onto an integer

Set `B = 2^-9`, `z = u*n`, `q = z + B` and let `RN` round to binary32, nearest-even. The two candidate expressions are `RN(q)` and `RN(RN(z) + B)`. For each relevant integer boundary `K`, it suffices that `q >= K` implies `a >= K` and `q < K` implies `a <= K`. For the fused expression this follows from monotonic rounding and exact representation of `K`.

For the split expression, let `g₋` and `g₊` be the gaps to the adjacent floats below and above `K`. For `K = 0` or `g₋ <= B`, `K − B` is a float and monotonic rounding gives both inequalities. Otherwise `g₋ >= 2B`, and `RN(K − B) = K`, with ties to even at `g₋ = 2B`. That gives the `q >= K` inequality. For `q < K` and `g₋ = 2B`, the first round is at most `K − 2B`. The rounded sum is at most `RN(K − B) = K`. For `g₋ > 2B`, the first round is at most `K`, and `g₊ >= g₋/2 >= 2B` gives `RN(K + B) = K`, again using even `K` at a tie. This includes gaps of different widths at positive and negative powers of two. Applying the inequalities at the adjacent integer boundaries leaves only one possible error, an integer candidate `K` reached from an exact `q < K`.

## Why the integer edge needs only 16 bits

For biased exponent `e <= 103`, the maximum `|z|` is `B − 2^-33`, attained just below `|u| = 2^-23` with `n = 16384`. That bound is representable, so the rounded first product in the split model obeys it too. Both final candidates are positive and at most `2B`. No integer-edge correction runs in this range, which includes signed zeros and subnormals.

Otherwise write `u = M/2^s` with signed significand `M`, `s = 150 − e` and `20 <= s <= 46`. At integer candidate `K`, the true scaled difference is

```text
R = (q − K)*2^s = M*n + 2^(s−9) − K*2^s.
```

The signed raw word gives `M` modulo `2^16` because the exponent and implicit bit start at bit 23. `K*2^s` vanishes modulo `2^16`. If `s−9 >= 16`, the offset vanishes too, so clamping its shift to 16 preserves the residue. The 32-bit product and sum preserve these low bits.

Scaling by `2^s` preserves the rounding lattice in this domain. Here `|M*n| < 2^38`, so the first rounding error in the split model is at most `2^13`. The scaled bias is at most `2^37`. The exact fused sum and the pre-round split sum have magnitude below `2^39`, so the final error is at most `2^14`. Thus `|R| <= 16384` for fused or `|R| <= 24576` for split. Both fit in signed 16 bits. Left shift by 16 followed by a negative i32 comparison therefore recovers the sign, including `R = 0` selecting the upper cell. The [integrated helper](../center.patch) uses one constant equal to 16 for both shifts.

## Center and test scope

The chosen half-integer `c = cell + 0.5` is exact in binary32. The residue and signed-high variants both return `RN(c * RN(1/n))`. The reciprocal contributes at most `|c|*2^-24` texels of error and rounding the coordinate contributes at most `1/128`. The total stays below `0.018` texels. A float multiply back by `n` and nearest-even quantization to a 1/256 grid add at most another `1/128` and `1/512`, respectively. All fit within the half-texel margin of these CPU models. [Signed-high comparison](../point-imul-proof/README.md)

```sh
python3 -B check.py
```

[check.py](check.py) uses exact rational inputs and independently compares both rounded candidates with exact floor, the `plainbits` arithmetic and host quantization models. Across 303,448 pairs the final centers agree, including 83,990 pairs with different candidates. At `u=ba2aaaab, n=3`, the fused candidate is negative and the split candidate is zero. Both choose cell −1. A signed 15-bit mutation fails both models separately. [results.txt](results.txt)

At exact boundary `u=3f7f8000, n=1`, an arbitrary one-step downward perturbation from `1.0` selects cell 0 instead of 1. The proof covers the two specified rounding expressions, and the measurements here are CPU checks. DXIL driver lowering, sampler hardware and the out-of-range fallback tap are outside those measurements.
