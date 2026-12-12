# Paired analysis for the four-way stereo XMA experiment

`analyze.py` reads the completed `factor.tsv` from the interleaved capture and writes four analysis tables plus a validation receipt. It uses the Python standard library. It compares the source pins and aggregate records declared by the capture. The capture builder and raw-event checker provide the separate binary and sample-level evidence.

```sh
python3 -B analyze.py /path/to/factor.tsv --out /path/to/analysis
python3 -B -m unittest -v test_analyze.py
```

The unit tests use in-memory fixtures. Actual result tables are produced from the supplied measurement TSV. From this directory, use `python3 -B crosscheck.py ../four ../repeat` for the independent rational-arithmetic check of 720 direct comparisons and 180 summaries per capture. Use `python3 -B report.py` to verify that the coverage totals, paired medians and order splits in [the summary](paired.md) match the two tables.

## Design and checks

| Variant | Workers | Decoder | Source identity |
| --- | ---: | --- | --- |
| A | 1 | Stock | `35746f06691f80007b0e9f7753aaadeacc196983` |
| B | 2 | Stock | `5857cebf8d2724876c358f0f852a1095c274a86e` |
| C | 1 | AVX2 | `3c34ea6766d01a0a26b62dc8885d373018df0b37` |
| D | 2 | AVX2 | `f4fa1c2935aa227a7937ca6d2d63e1b0e887b33c` merge tree |

There are 384 process rows across eight cells. Each runtime has 12 four-way blocks per combination of voice count and probe type. The balanced 16-voice case uses a 12-block ring and 400 ticks. The balanced 96-voice case uses a four-block ring and 300 ticks. Both request four blocks per tick per voice. A block holds 64 interleaved stereo pairs. At 48 kHz the default tick covers 256 sample frames over 5.333333 ms. Each voice is checked against a reference PCM prefix before timing. A cell can use native Linux or a Windows GNU binary under Wine, and the plain and refill probes have separate cells.

The verifier requires all four variants exactly once within each block, the prescribed order and position, matching configuration and the full source identities. Within each cell, each variant occupies each position three times. Each ordered adjacent pair occurs three times and each direct contrast has six blocks in each relative order. Dispatch lateness, delivery, accepted requests, pairing and tail counters are checked before latency results are used.

## Estimands

Take endpoints from the same `platform`, `kind`, voice count and experimental block. Each refill endpoint is the recorded per-process P50 or P95, so this analysis summarizes differences of process quantiles. It preserves each block's values and computes medians across block contrasts. Negative latency differences mean faster observed replacement publication, and negative resource or shortage differences mean lower observed cost or fewer missing blocks.

| Comparison | Within-block difference |
| --- | --- |
| Two workers with the stock decoder | `B − A` |
| Two workers with the AVX2 decoder | `D − C` |
| AVX2 with one worker | `C − A` |
| AVX2 with two workers | `D − B` |
| Combined | `D − A` |
| Additive interaction | `(D − C) − (B − A)` |

The additive interaction measures how the absolute worker difference changes with the decoder. Its parallel formulation is `(D − B) − (C − A)`. For positive values, `(D/C)/(B/A) = A·D/(B·C)` asks how much the worker multiplier changes with the decoder, relative to the stock worker multiplier. A value below one indicates a smaller worker multiplier with AVX2, and one indicates multiplicative equality within the measured block. The summary includes the median ratio, geometric mean across positive ratios and direction counts. The additive and multiplicative scales answer different questions and can show different directions.

Direct percent changes use each block's candidate/base ratio. A zero base leaves the absolute difference available and the relative change undefined. The geometric mean uses positive ratios only, with the denominator count reported. All four values must be positive to compute a ratio of ratios. Missing blocks use absolute counts. A P95 comparison is conditional on the requests the producer accepted and paired. Shortfalls remain visible in the delivery counts.

## Output and reading order

- `contrasts.tsv` gives block medians, ranges and sign counts. Each direct comparison has an overall result and separate candidate-first and candidate-second results. The interaction has an overall result and one row per four-arm order. A direction that changes across strata warrants care when carrying a magnitude forward.
- `blocks.tsv` retains the A–D values, block order, direct differences, additive interaction and the exact integer numerator/denominator of each available ratio. `coverage.tsv` keeps demand, delivery, shortage, dispatch and refill tail counts by arm. `design.tsv` shows position and predecessor counts. `validation.json` records the input digest and source identities.
- CPU comparisons come from the plain runs and include the consumer plus all worker threads. Wine's process counters have shown 10 ms steps. `coverage.tsv` reports zero readings and any readings off that grid for each Wine plain arm. End-of-phase RSS or working set stays separated by probe type because the refill observer allocates its own records. A lifetime peak covers a different interval.
- The latency endpoints include host scheduling between the accepted read command and APU ring publication. The observer can contribute timing and resource overhead. The experiment addresses synthetic workloads at the pinned sources on these runtimes. Native Windows scheduling, game workloads and device output remain separate measurements.
