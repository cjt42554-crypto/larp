# Signed zero in GFX10 legacy multiply

`V_MUL_LEGACY_F32` uses the DX9 zero rule. A zero factor yields `0x00000000`, including `-3 × +0` and `-0 × NaN`. The compute fixture feeds synthetic GFX10 opcodes through LARP and reads the result as `u32` from a raw UAV. It checks zero operands separately from nonzero inputs whose products round or flush to zero. [AMD RDNA ISA, V_MUL_LEGACY_F32](https://www.amd.com/content/dam/amd/en/documents/radeon-tech-docs/instruction-set-architectures/rdna-shader-instruction-set-architecture.pdf#page=140)

## Mainline candidate and independent readback

The [candidate commit](https://github.com/cjt42554-crypto/larp/commit/47fb63c0a18a06279d2ce06fe20731db59ba152f) changes the zero test only when both factors are direct signed or unsigned 32-bit integer conversions. Every nonzero integer in that range converts to a finite nonzero f32. Comparing the source integers is therefore sufficient. The multiplication and final positive-zero selection are unchanged. Other operand forms retain their previous handling.

The [integer-pair test](compare.rs) tried 28 input bit patterns per factor, all four signed and unsigned combinations and the 0, 2 and 7 host-float settings. This covers 9,408 readbacks per arm and adapter. The inputs include 0, negative values, the limits of the integer ranges and values either side of the binary32 exact-integer boundary. The observed AMD differences were exclusively `0x80000000` vs the required `0x00000000`.

| Physical device | Main `5a58cdce` | Candidate |
| --- | ---: | ---: |
| AMD `1002:13c0` RADV 26.2.4, maximum wave width 64 | 132 / 9,408 wrong | 0 / 9,408 wrong |
| NVIDIA `10de:2d59` RTX 5060 Laptop 620.73.04, maximum wave width 32 | 0 / 9,408 wrong | 0 / 9,408 wrong |

The [per-input-class table](integer-products.tsv) shows the same pattern at all three settings. For each setting, AMD produced 22 negative zeros with two signed conversions and 11 with each of the two mixed-sign conversion orders. The unsigned-only pairs matched. Every nonzero product matched. The earlier [#5565 branch](https://github.com/cjt42554-crypto/larp/tree/776efe6a8e9751b02ef18778af9dd44507755760/experiments/legacy-multiply-5565) has a different lowering and two additional, independent constant-factor cases.

## Translation cost and emitted bytes

The measurement uses the existing synthetic compute program builder. Each measured block translates 12 short programs under three float modes, 64 times each. That is 2,304 translations per modelled host profile. The Rust fixture excludes the helper's optional validator DLL lookup from both timed arms. It includes program construction, IR, lowering and DXIL generation. Initialization, output dumps, warm-up and Wine process startup are outside the timer.

| Modelled profile | Median main block, ms | Median candidate block, ms | Median paired change | Paired quartiles |
| --- | ---: | ---: | ---: | ---: |
| AMD, 64 | 193.554 | 193.079 | −0.21% | −0.91% to +0.45% |
| NVIDIA, 32 | 191.839 | 190.706 | −0.58% | −1.00% to +0.01% |

The 32 pairs comprise two alternating 16-pair batches with opposite starting orders. Both interquartile ranges include zero. The data do not establish a speedup. [Run one](matched-bench.tsv), [run two](reversed-bench.tsv), [summary](timing.tsv). The tested host was a Ryzen 9 9955HX, pinned to logical CPU 29 under Wine 11.0 Staging (GE-Proton11-16). The Rust 1.100.1 Windows GNU test profile used optimization level 2, LTO off, debug info off and incremental compilation off.

[DXIL fingerprints](dxil.tsv) show that both arms emitted all 72 containers. Nine of 36 changed in each profile, namely the two-signed and two mixed-order programs at each of three float modes. The other 54 were byte-identical. No container changed length. The largest byte-length change was zero. This small synthetic corpus does not establish coverage, performance or GPU execution cost for a title.

## Rebuild the paired checks

Use two new source directories. From this kit, set `REPO` to a clone containing the pinned commit. Set up DXC, Rust and the target's C/C++ toolchain first.

```sh
set -euo pipefail
kit="$PWD"
rev=5a58cdce4cc0caf9c25b649778086c44e8be468c
for arm in stock fix; do
    mkdir "$arm"
    git -C "$REPO" archive "$rev" | tar -C "$arm" -xf -
    if [[ "$arm" == fix ]]; then
        (cd fix && git apply --whitespace=error-all "$kit/legacy-zero-int32-guards.patch")
    fi
    python3 install-compare.py "$arm"
    (cd "$arm" && CARGO_TARGET_DIR="$kit/build-$arm" CARGO_PROFILE_TEST_OPT_LEVEL=2 \
        CARGO_PROFILE_TEST_LTO=off CARGO_PROFILE_TEST_DEBUG=0 CARGO_INCREMENTAL=0 \
        cargo test --locked --target x86_64-pc-windows-gnu -p larp-shader --lib \
        --no-run --message-format=json) > "$arm.jsonl"
    jq -er 'select(.reason=="compiler-artifact" and .target.name=="larp_shader" and .profile.test) | .executable' \
        "$arm.jsonl" > "$arm.path"
done
python3 -B analyze.py
```

Run each binary on each selected adapter with the arguments below in a fresh process. A complete readback has an `ADAPTER` marker, 12 `READBACK` records and a `RESULT 9408` total. The stock AMD run fails the final strict assertion after logging the complete count.

```text
--test-threads=1 --nocapture --ignored --exact emit::buffer_tests::gpu::compare::integer_products
```

For CPU timing, [run-timing.py](run-timing.py) implements the two counterbalanced batches. Use a private display and a separate, initialized Wine prefix. Select an available logical CPU.

```sh
python3 -B run-timing.py "$(cat stock.path)" "$(cat fix.path)" new-data --wine "$WINE" --cpu 29
python3 -B analyze.py new-data
```

For byte comparison, run the same binaries once each with `--test-threads=1 --nocapture --ignored --exact emit::buffer_tests::gpu::compare::translation`. Set the fixture-only `LARP_TEST_EXPORT` to a separate existing Windows-visible directory for each arm. The test writes its 72 synthetic programs and skips timing. Use `python3 compare-outputs.py before-dir after-dir` to regenerate the size and hash table. The candidate adds no runtime switches.

## Reproduce the smaller arithmetic matrix

Apply `refined-matrix.patch` to `b4f5949d428947883898a41889495741b4473550` in a disposable source tree. Build the Windows GNU `larp-shader` library test executable with a Windows GNU linker and a dedicated target directory. The recorded cross-build used Rust 1.100.1, `-Clink-arg=-static` and `-Clink-arg=-luuid`. Parse Cargo's artifact record to locate the executable.

```sh
cargo test --locked -p larp-shader --lib --target x86_64-pc-windows-gnu \
  --no-run --message-format=json > build.jsonl
jq -r 'select(.reason == "compiler-artifact" and .target.name == "larp_shader" and .profile.test) | .executable' build.jsonl
```

Run that test executable with an isolated D3D12 device environment. For a Proton comparison, select each Vulkan ICD explicitly and retain the full libtest output.

```text
larp_shader.exe --test-threads=1 --nocapture --ignored emit::buffer_tests::gpu::legacy_zero_matrix --skip integer_ --skip operand_select --skip dump_dxil
```

`DEVICE` identifies the physical adapter. Each `SUMMARY` must report 105 comparisons. This count covers direct signed and unsigned conversions, their combinations with an inline constant or raw bits, an entirely dynamic pair and positive and negative inline constants paired with raw values. Signed zero, NaN, infinity and nonzero controls use integer bit assertions. The extra `DENORMAL` lines record the three mode-sensitive cases separately. The harness forces `LARP_HOST_FLOAT` bits 0, 2 and 7 through its thread-local test override. Production resolves them to zero on non-NVIDIA devices.

For a DXIL comparison, set `LEGACY_ZERO_DXIL_DIR` to an existing directory visible to the test process and remove `--skip dump_dxil`. Run `dxc -dumpbin path/to/shader.dxil` on any of the resulting 63 synthetic compute programs. The matrix patch also contains the first-round treatments. They can be selected with `--ignored --exact` and the fully qualified function names ending in `integer_select`, `integer_mask`, or `operand_select`.

## Observations

The same Windows GNU executable ran under vkd3d-proton `020fc9441762f67+` on two physical adapters.

| Lowering | AMD RADV 26.2.4, `1002:13c0` failures | NVIDIA 620.73.4, `10de:2d59` failures |
| --- | ---: | ---: |
| Original float comparisons and float select | 9 / 105 | 0 / 105 |
| Source integer comparisons and float select | 0 / 105 | 0 / 105 |
| Result masked as an integer only for two provably finite factors | 0 / 105 | 0 / 105 |

RADV returned `0x80000000` for both orders of signed `-3` and signed `0`, and for signed `-3` with unsigned `0`. This was repeatable at all three float settings. All three forms gave the same observed `-0` for a negative underflow from normal nonzero inputs, and the same two denormal observations on both adapters.

- The original `signed-finite` DXIL contains two `sitofp`, `fmul` without fast-math flags, two `fcmp oeq`, `or i1`, and `select` with a float `+0`. The result is bitcast before `rawBufferStore.i32`. A first-round `i32 select` folded back to this float select in LARP and reproduced the failure.
- Source-integer comparisons emit two `icmp eq i32` on the inputs of the conversions. The product, `or`, select and raw store follow the original form. Six synthetic DXIL containers changed across the three float settings, all for signed/signed or signed/unsigned conversions. Each remained 2,336 bytes. The other 15 were byte-identical.
- The finite-only mask emits `icmp eq i1`, `sext` and `and i32` after floating-point zero comparisons. Nine synthetic DXIL containers changed, increasing by 8 or 12 bytes each. The other 12 were byte-identical.
- The first-round operand-select shape tested the arithmetic of the form proposed by #5565 on pinned main. It produced 12 / 87 mismatches on RADV and 24 / 87 when forced on NVIDIA. The upstream head gates the rewrite to AMD under Wine in the wave64 path. Its documented tradeoff includes the sign of zero. [larpcity/larp #5565](https://github.com/larpcity/larp/pull/5565)

The signed-zero loss occurs after LARP's flags-free float comparison and select have been emitted. The source at the vkd3d-proton revision's `dxil-spirv` dependency reserves SPIR-V `SignedZeroInfNanPreserve` for particular producer or instrumentation paths. Mesa 26.2.4 contains separate rewrites that combine floating equal-to-zero tests, recognize `fmulz`, and fold `fmulz` on finite operands when signed-zero preservation is absent. These are a candidate explanation for the runtime result. An optimized NIR or ISA trace would identify the exact rule sequence. [dxil-spirv at `993e868a`](https://github.com/HansKristian-Work/dxil-spirv/blob/993e868a4613967770ce749180fe8f5472c134a4/dxil_converter.cpp#L7818), [Mesa 26.2.4 algebraic rules](https://gitlab.freedesktop.org/mesa/mesa/-/blob/mesa-26.2.4/src/compiler/nir/nir_opt_algebraic.py)

## Production candidate

Use `legacy-zero-int32-guards.patch` on `5a58cdce4cc0caf9c25b649778086c44e8be468c`. The change substitutes source integer zero tests if both factors come directly from 32-bit integer-to-f32 conversions and the multiply requires the full guard. Any nonzero `i32` or `u32` has magnitude at least 1 after conversion, so these predicates are equivalent under every f32 rounding and denormal mode. The three callers use the same product rule for `v_mul_legacy_f32`, `v_mac_legacy_f32`, and `v_mad_legacy_f32`. The guard applies across hosts. The helper recognizes direct conversions, so raw floats, modified float values and other producers still use the floating predicate. This bounds the source change to the failing lowering shape.

For a red/green check, apply `legacy-zero-test-control.patch` to a separate copy of the same commit for RED. Build each copy with its own Cargo target directory. Run the existing GPU test with the new signed/unsigned input as well as its original inputs.

```text
larp_shader.exe --test-threads=1 --nocapture --exact emit::buffer_tests::gpu::legacy_mul_of_zero_is_plus_zero_whatever_the_signs
```

On the recorded AMD RADV adapter, the control failed all three runs at signed `-3` times unsigned zero with `0x80000000`. The candidate passed all three runs. Both control and candidate passed all three runs on the NVIDIA adapter. The binaries came from distinct Windows GNU Cargo targets.

**Cache impact is FULL.** The production patch modifies `lower.rs` and `bitcode.rs`. Both files are global translation cache inputs through `larp_shader::sources()`. The build hash therefore invalidates stale kept translations across hosts. The changed lowering is independent of environment and device identity, so the existing build hash is sufficient.

The smaller matrix checks authored compute inputs on two Linux backends. Native Windows, forced hardware wave sizes, full-corpus translations and GPU timing remain untested. The matrix was run against a mainline transplant of the operand-select arithmetic, so the #5565 head has its own integration and verification scope.

AI-assisted.
