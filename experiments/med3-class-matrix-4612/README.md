# MED3 fixed-FP_DENORM regression matrix for #4612

This experiment checks signed zero, finite signs, infinity and signaling NaNs across native wave32/wave64 and translated guest wave32/wave64. It holds the guest FP32 denorm field at 0 and tests literal IEEE writes of 0 and 1. See `upstream.md` for the result table. [Issue comment](https://github.com/larpcity/larp/issues/4612#issuecomment-7552370875)

## Method

The GFX10 fixture explicitly sets `hwreg(HW_REG_MODE,4,2)` to 0 after the IEEE write and before `V_MED3_F32`. Native gfx1036 readbacks report MODE `0x000000c0` and `0x000002c0`, including the unchanged flushed FP32 input/output setting in bits 5:4. The two capture adapters, AMD `1002:13c0` and NVIDIA `10de:2d59`, both used GE-Proton11-16 with VKD3D-Proton `020fc9441762f67+` and `LARP_HOST_FLOAT=0`. The translated tests exercise guest wave flags. Their one-thread groups make no claim about the physical wave width used for the translated shader. All arithmetic operands and results are loaded and stored as raw binary32 words. [RDNA2 MODE register](https://docs.amd.com/api/khub/documents/Et~wpu9g~Ffl7d9q0QZ~Og/content#page=24) · [Native dispatch MODE observations](https://github.com/cjt42554-crypto/larp/tree/1f8ffa063919096d013e38dcf1f727fbbe6a1946/experiments/med3-dispatch-4612)

The direct corpus uses 143 non-subnormal triples from the native descriptor and literal-write test plus six additional negative-sNaN-in-finite-triple cases from the native runtime-write test. The 32 literal-bound cases use the constant permutations `(x,-0,+0)` and `(-0,+0,x)`. These were reread on physical gfx1036 in both wave widths. The exact guest instruction tails are in `inputs/programs.tsv`, with runtime root words in `inputs/vectors.tsv` and the expanded endpoint operands in `inputs/endpoint-inputs.tsv`. The host retains its existing FP32 denormal policy throughout. Numeric source captures under `origins/` let `inputs.py` regenerate the comparisons. [Initial native test archive](https://github.com/cjt42554-crypto/larp/tree/4055c775fa70d91dfb9339f1612e420ac1d4e89b)

`results/matrix.tsv` treats either NaN encoding as one accepted result class. Non-NaN results require the exact binary32 word, including zero and infinity signs. The table also preserves diagnostic counts for differing NaN bits and quiet bits. All final explicit IEEE-on dynamic outputs happen to match the native raw bits in these captures. IEEE-clear dynamic outputs retain AMD's 12 and NVIDIA's 10 NaN-bit differences per width. Four and two of those respectively affect the quiet bit. Their required NaN classes agree.

## Nine native witnesses for the in-tree test

`results/native-nine.tsv` lists the nine raw triples and both native results for `med3_ieee_result_classes_with_fixed_denorm_mode`. For this fixture, both descriptor mode fields start at their opposite values. The kernel explicitly clears FP_DENORM32, waits, writes IEEE, waits and then executes `V_MED3_F32`. LLVM disassembly and kernel code-object hashes are under `native/evidence/`. The kernel reads back the MODE register after two VALU instructions without intervening writes. `results/native-nine-raw.tsv` records all 256 lane observations. MBCNT repeats 0–31 twice in wave32 and counts 0–63 in wave64. Each witness runs once in each half of the workgroup, with the same results on both physical widths.

All nine expected class and sign comparisons pass for both modes. The two IEEE-set NaN results have native bits `0x7fc12345`. That value describes the tested native hardware and is useful for tracing the selected case. The regression assertions accept the NaN class.

## Independent checks and provenance

`score.py` classifies directly from uint32 masks. `crosscheck.py` independently checks the same counts using decoded floating-point values and floating-point predicates. `results/differences.tsv` preserves each disagreement with baseline, native and candidate raw results. The 72 residual disagreements across the AMD literal-bound measurements are all exact matches to the corresponding base outputs. No direct-input residual remains.

`results/dxil.tsv` records per-configuration hashes and sizes for baseline `9e67deae`, `d2a832c2`, and final `7eeb875d`. The latter two generated identical bytes in a fresh direct comparison across three shapes, two vendor profiles, both guest widths, and IEEE on, off, and untouched. All 108 instances passed DXV 1.10.2611.19. This static equivalence covers the programs in this packet. The separately tested dynamic MODE control-flow programs exercise behavior beyond the static matrix. [Base](https://github.com/larpcity/larp/commit/9e67deae61b30935407fdf248085f8a98af71c78) · [Static revision](https://github.com/cjt42554-crypto/larp/commit/d2a832c2823b5bc3e89e78c1a4511b95309e3ef5) · [Integrated revision](https://github.com/cjt42554-crypto/larp/commit/7eeb875d98486c0b72f6d4e9672e6ebfa3fcf280)

`results/timed-container-equality.tsv` records a separate comparison for eight static throughput and dependency programs. Their container bytes and binding descriptions also agree between exact `d2a832c2` and `7eeb875d`.

The archived numeric result tables can be rebuilt offline. `results/sources.tsv` records the exact lowering source and executable hashes. `SHA256SUMS` verifies the source-only packet. Rust fixture helpers and the native and Python sources are distributed under GPL-3.0-or-later. All numerical inputs are synthetic.

```sh
sha256sum --check SHA256SUMS
python3 -B inputs.py --out rechecked-inputs
for name in vectors.tsv endpoint-inputs.tsv native-dynamic.tsv programs.tsv; do
    diff -u "inputs/$name" "rechecked-inputs/$name"
done
python3 -B score.py --counts-only --output rechecked
python3 -B crosscheck.py --matrix rechecked/matrix.tsv
python3 -B native_nine.py check
diff -u results/matrix.tsv rechecked/matrix.tsv
diff -u results/differences.tsv rechecked/differences.tsv
```

The nine-case native fixture uses Clang/LLVM 21 AMDGPU assembly support, LLD, HIP 7 and physical gfx1036 `1002:13c0`. Use `--clang`, `--lld` and `--objdump` to override the program paths where needed.

```sh
python3 -B native_nine.py build --lld /path/to/ld.lld
python3 -B native_nine.py run --output native-rechecked
diff -u results/native-nine.tsv native-rechecked/native-nine.tsv
python3 -B native_endpoints.py --output native-rechecked/endpoints.tsv
diff -u inputs/native-endpoints.tsv native-rechecked/endpoints.tsv
```

To regenerate actual DXIL and D3D12 readback, use a clone with the three pinned revisions and Rust 1.99.1. Supply `MED3_LARP_REPO`, `MED3_MINGW`, `MED3_SYSROOT`, `MED3_WINE`, and `MED3_WINEPREFIX` for the Linux Windows-GNU cross build and a Wine prefix with DXGI/VKD3D-Proton configured. Start with the sample inputs already saved. `build.sh` archives each revision and adds only the test module. `run.sh` checks the device ID and software adapter flag. These commands are for a scratch copy.

```bash
bash build.sh base 9e67deae61b30935407fdf248085f8a98af71c78
bash build.sh d2 d2a832c2823b5bc3e89e78c1a4511b95309e3ef5
bash build.sh final 7eeb875d98486c0b72f6d4e9672e6ebfa3fcf280
for gpu in amd nv; do
    for wave in 32 64; do
        for rev in base final; do
            DXVK_CONFIG='dxgi.hideNvidiaGpu = False' bash run.sh "$rev" "$gpu" 0 "$wave" physical
        done
        bash run.sh d2 "$gpu" 0 "$wave" emit
    done
done
python3 -B score.py --dxv /path/to/dxv --output rechecked
```
