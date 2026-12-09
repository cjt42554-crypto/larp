# MED3 IEEE lowering CPU and DXIL comparison

The baseline is `9e67deae61b30935407fdf248085f8a98af71c78`. The candidate applies `frozen.patch` with SHA-256 `1e45a3b34b82e3680106d7c8bc2fc04803256fbbfe43442d1dfc4c6e2e292b9e` to that same revision. The build script decodes the bundled Base64 text to retain the patch's exact whitespace and checks its hash. A tiny fixture builds synthetic GFX10 compute programs with root constants and a raw output buffer. The measured interval covers production IR construction, control flow, resource and IO analysis, and DXIL emission. Input creation, validation, file IO and executable startup take place outside that interval. [Upstream issue #4612](https://github.com/larpcity/larp/issues/4612)

## DXIL

Of 29 shader and host-profile configurations, **20 produced byte-identical baseline and candidate DXIL** and nine changed. The identical configurations cover the scalar, float ALU, diamond, loop and FP16 rounding-join controls, as well as MED3 with IEEE off, untouched or ambiguous at a control-flow join. The affected configurations all have known IEEE on. All **14 unique DXIL containers** passed Microsoft DXV 1.10.2611.19. [Container sizes and hashes](primary/summary.tsv) · [Validation](verified.tsv)

| Known IEEE-on fixture | Baseline DXIL | Candidate DXIL | Difference |
| --- | ---: | ---: | ---: |
| Three dynamic operands | 2,680 B | 2,796 B | +116 B |
| Three dynamic operands with the VOP3 clamp bit | 2,740 B | 2,860 B | +120 B |
| Three dynamic operands with multiply-by-two OMOD | 2,700 B | 2,796 B | +96 B |
| Two constant bounds, host clamp mask disabled | 2,668 B | 2,728 B | +60 B |
| Two constant bounds, host clamp mask enabled | 2,600 B | 2,728 B | +128 B |

## Warm CPU time

Both executables used the repository's release profile with Rust 1.99.1 and the native Linux target. Resident processes were pinned to the same logical CPU on the Ryzen 9 9955HX. Each configuration uses 80 paired batches of 192 translations per executable, with pair order alternating between baseline first and candidate first. Before collecting pairs, each process compiles and checks its fixture 64 times and runs four warm-up batches of 192. The statistics use each pair's percentage change. The hardware labels select translator settings in these CPU-only runs.

| Three dynamic operands, known IEEE on | Primary paired median | Primary P10 to P90 | Independent repeat median |
| --- | ---: | ---: | ---: |
| NVIDIA wave32, host mask 0 | +2.36% | −2.63% to +10.06% | +4.40% |
| NVIDIA wave32, host mask 4 | +3.10% | −3.96% to +11.16% | +1.91% |
| AMD wave64, host mask 0 | +3.11% | −2.76% to +11.19% | +3.21% |

The dynamic IEEE-on medians increase by 1.30–2.05 µs in the primary run and by 0.94–1.51 µs on repeat. The NVIDIA mask-4 case with the instruction's clamp bit increases by 7.85% in the primary run and 5.81% on repeat. The constant-bound NVIDIA mask-0 case increases by 7.91% and 4.05%, respectively. The repeat and A/A configurations were selected after the primary sweep. The A/A controls use two copies of the baseline executable and show paired median changes from −1.75% to +2.38% with P10 to P90 spanning zero in all five configurations. P10 to P90 is the empirical spread of the measured pairs. These are warmed synthetic CPU translations, and the variation matters when interpreting differences of a few percent. [Primary pairs](primary/pairs.tsv) · [Repeat pairs](repeated/pairs.tsv) · [A/A control](self-control/summary.tsv)

## Reproduce

Run `sha256sum -c SHA256SUMS` and `python3 -B audit.py` to check the bundled text records and their derived statistics.

Use Linux, Git, Python 3, Rust, and Microsoft DXV. Choose an available logical CPU for the benchmark processes. A fresh source directory and Cargo target are prepared for each version.

```sh
bash build.sh /path/to/larp baseline
bash build.sh /path/to/larp fixed
cpu=13
python3 measure.py --cpu "$cpu" --pairs 80 --batch 192 --results repro-main
python3 check_outputs.py --results repro-main --out repro-validation --dxv /path/to/dxv
python3 measure.py --cpu "$cpu" --pairs 80 --batch 192 --compare-to baseline \
  --match '(nvidia32-0-(scalar-int|mixed-diamond|med3-on)|nvidia32-4-med3-on-clamp|amd64-0-med3-on)' \
  --results repro-aa
python3 measure.py --cpu "$cpu" --pairs 80 --batch 192 \
  --match '(nvidia32-0-(scalar-int|mixed-diamond|med3-on|med3-bound-on)|nvidia32-4-(med3-on|med3-on-clamp)|amd64-0-med3-on)' \
  --results repro-repeat
```
