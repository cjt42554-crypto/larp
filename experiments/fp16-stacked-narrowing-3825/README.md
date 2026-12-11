# Fused half rounding on the updated #3825 head

#3825 head `c362fe05` carries the same stable patch as the previously verified `8576b5f3`. Merging the published #4489 integer-oracle test commit `22cb6ac5` into `c362fe05` produced tree `2521015368b82d7ccded74874172a6fb19e2f148` with only the fused lowering and its enabled test added. These are reproducible inputs for the intended order of the two changes. A separate merge check of #3825 against `main` at `e04f8f0a` reported a conflict in `buffer_tests.rs`. [#3825 head](https://github.com/larpcity/larp/commit/c362fe0566c5c8af350789b1de3df218870a22c1) · [Fused oracle test commit](https://github.com/cjt42554-crypto/larp/commit/22cb6ac50603c16ccf1c6a3a67472ec33e2efe26) · [Maintainer's stack request](https://github.com/larpcity/larp/pull/3825#pullrequestreview-6267752603)

The complete fixture ran the three fused instructions for both guest widths and both implemented rounding modes. The old lowering returned `00013e02` where the oracle expects `00013e01` on both physical adapters. The new stack passed 576 arithmetic halves and 288 preserved high halves on Radeon `1002:13c0` with RADV 26.2.4 and RTX 5060 Laptop with NVIDIA 620.73.4. The original #3825 narrowing unit passed in both versions on both GPUs. The adapter selection and the complete fixture used synthetic compute dispatches through GE-Proton11-16 and VKD3D-Proton `020fc9441762f67+`. [Test outcomes](results/test-outcomes.tsv)

Four additional witnesses proposed for toward-zero rounding were included in the full test and run independently. The previous lowering passes their nearest-even answers. The first toward-zero witness returns `03ff0002` on both GPUs where the expected packed destination word is `03ff0001`, preserving the high half while changing the least subnormal step in the low half. The stacked candidate passes the isolated witnesses in both rounding modes on both GPUs. [Proposed input cases](https://github.com/larpcity/larp/pull/4489#issuecomment-7554597417)

The physical Radeon wave64 fixture kept fixed 64-lane subgroups in both versions. Both returned exactly the same lane-control and 332,032 narrowing words over 5,188 dispatches and 10,356 distinct signed binary32 inputs. The narrowing table and raw SHA-256 match the earlier physical result on `8576b5f3`. The two DXIL containers match the earlier artifacts and pass Microsoft DXV 1.10.2611.19. The result is a separate check on non-fused conversion through the exact updated #3825 code. [Physical subgroup and DXV records](results/wave64-bindings.tsv) · [Reduced output](results/narrowing-wave64.tsv) · [Earlier capture](https://github.com/cjt42554-crypto/larp/tree/e585e900f43f4f50a4de87d824d8e16de7a2ee2f/experiments/fp16-enabled-4184)

## Verify and replay

Check the saved numerical result with Python 3.12 or newer.

```sh
sha256sum -c SHA256SUMS
read expected_hash < results/narrowing-raw.sha256
python3 -B audit-narrowing.py results/narrowing-wave64.tsv "$expected_hash"
```

Use a checkout containing the two pinned commits. `prepare.py` reconstructs each production snapshot with the test-only overlays. Run it in a scratch location.

```sh
python3 -B prepare.py /path/to/larp scratch-base baseline
python3 -B prepare.py /path/to/larp scratch-stack candidate
python3 -B prepare.py /path/to/larp scratch-base-witness baseline --witnesses-only
python3 -B prepare.py /path/to/larp scratch-stack-witness candidate --witnesses-only
```

Build each snapshot's `larp-shader` library test with `cargo test --locked -p larp-shader --lib --no-run`. The two larger fixtures run as enabled tests through `fused_half_multiply_add_rounds_once` and `f16_narrowing_to_nearest_even_matches_its_model_on_the_gpu`. Select only those two tests when running that snapshot. The replay used Rust 1.99.1 for Windows GNU, a MinGW static link and a separate GE-Proton prefix per hardware adapter. [Original fixture build and hardware method](https://github.com/cjt42554-crypto/larp/blob/e585e900f43f4f50a4de87d824d8e16de7a2ee2f/experiments/fp16-enabled-4184/README.md)

In each `--witnesses-only` snapshot, run `fused_half_multiply_add_rounds_once` with `LARP_FP16_WITNESS_MODE=rne` and then `rtz`. The Radeon wave64 replay uses that same snapshot's `narrowing_runs_at_physical_wave64` test with `WAVE64_OUTPUT` set to a scratch directory and `WAVE64_PCI_DEVICE=13c0`. Take the RADV shader log with `RADV_DEBUG=shaders` and retain only the two shader identifiers with their 64-lane subgroup records. To check a new wave64 readback, pass `--capture` with that output directory to `audit-narrowing.py`. The analyzer checks every lane against a rational rounding model and reconstructs the archived SHA-256 from the reduced table.
