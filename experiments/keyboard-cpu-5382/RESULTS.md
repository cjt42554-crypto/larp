# Matched input CPU results

The comparison completed 16 A/B pairs, 256 CPU measurement blocks, 16,384 poll timings and 1,024 WndProc timings. Each A/B member used the same fixed 125 Hz schedule and same CPU affinity.

## Scheduled CPU time

Values are median microseconds of scheduled CPU per poll, calculated from 64-poll blocks. Percentages are median within-pair changes and may differ from the ratio of the two displayed medians.

| Window | Keyboard state | Poll thread A → B | Paired change | Window thread A → B | Both threads A → B | Paired change |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Title | No held keys | 22.70 → 7.47 | -68.90% | 14.81 → 16.79 | 37.35 → 24.26 | -41.79% |
| Title | Four held keys | 24.31 → 8.51 | -64.24% | 16.76 → 16.11 | 40.91 → 24.62 | -40.55% |
| Title | 31.25 transitions/s | 22.97 → 6.92 | -69.46% | 19.53 → 17.57 | 42.23 → 24.48 | -37.03% |
| Presenter | No held keys | 22.95 → 6.97 | -69.88% | 14.73 → 14.80 | 37.69 → 21.77 | -43.90% |
| Presenter | Four held keys | 23.35 → 7.64 | -67.16% | 14.45 → 13.72 | 37.76 → 21.36 | -42.56% |
| Presenter | 31.25 transitions/s | 22.66 → 7.21 | -67.88% | 19.79 → 18.74 | 42.72 → 25.95 | -36.13% |

The combined client CPU time in the movement load decreased in all 16 pairs on each window. The standalone window thread did not show a consistent directional change. Its movement-load paired quartiles span zero on both windows. The no-query control also has combined paired medians close to zero and wide quartiles.

| Window | Movement combined change Q1 to Q3 | AB median | BA median |
| --- | ---: | ---: | ---: |
| Title | -48.60% to -23.46% | -36.43% | -42.01% |
| Presenter | -47.03% to -29.92% | -42.76% | -28.99% |

## Movement wall-time percentiles

| Window | Timed body | Samples per role | p50 A → B (µs) | p95 A → B (µs) | p99 A → B (µs) |
| --- | --- | ---: | ---: | ---: | ---: |
| Title | Host key query | 1024 | 18.10 → 2.60 | 25.90 → 5.50 | 36.50 → 9.10 |
| Title | Movement WndProc | 256 | 0.80 → 0.90 | 5.70 → 4.80 | 8.50 → 5.90 |
| Presenter | Host key query | 1024 | 18.10 → 2.60 | 24.90 → 5.30 | 32.50 → 9.00 |
| Presenter | Movement WndProc | 256 | 0.60 → 0.60 | 5.30 → 4.10 | 7.40 → 6.20 |

## Pacing and clock checks

The median spacing between scheduled movement transitions ranged from 31.9998 to 32.0001 ms across both windows and roles. The shortest and longest observed spacing were 31.770 and 33.702 ms. No movement poll started a whole 8 ms period late.

The independent parked-thread calibration accounted for 19,600,524 ns in schedstat and 19,600,524 ns in the POSIX clock. Its smallest observed positive scheduler increment was 10,199 ns and the shortest real polling-thread block was 393,851 ns. Each of the 32 Wine clock checks observed a 100 ns positive elapsed-time step and a 10 ms Win32 thread-CPU step. The short WndProc medians sit near the elapsed-time timer's observed scale. The control and complete distributions are retained.

These measurements cover only the synthetic client keyboard workload. Whole-game CPU, frame latency, native Windows and external Wine server or Xvfb CPU are outside its scope.

[Raw CPU](data/raw/cpu.tsv) · [Paired statistics](data/summary/cpu_summary.tsv) · [Raw poll timings](data/raw/poll.tsv) · [Raw WndProc durations](data/raw/wndproc.tsv) · [Pacing](data/summary/pacing_summary.tsv) · [Clocks and replay](README.md)
