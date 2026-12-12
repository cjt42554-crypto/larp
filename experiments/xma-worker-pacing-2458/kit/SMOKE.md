# Native Linux smoke results

Both arms were built with Rust 1.100.1 in release mode. The short processes ran under Linux x86-64 on a Ryzen 9 9955HX with affinity to logical CPUs 16–19. There were 12 validated runs per build kind (`plain` and `latency`). Each arm ran the six workload cases below once per build kind.

| Case | Voices | Ring blocks | Blocks per voice per tick | Ticks | Demand | Delivered | Missing | Slot shortfalls | Ticks with shortfall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `idle` | 4 | 12 | 4 | 12 | 0 | 0 | 0 | 0 | 0 |
| `balanced-1` | 1 | 1 | 1 | 20 | 20 | 20 | 0 | 0 | 0 |
| `balanced` | 4 | 12 | 4 | 24 | 384 | 384 | 0 | 0 | 0 |
| `even` | 4 | 12 | 4 | 24 | 384 | 384 | 0 | 0 | 0 |
| `odd` | 4 | 12 | 4 | 24 | 384 | 384 | 0 | 0 | 0 |
| `starved` | 2 | 5 | 2 | 10 | 40 | 10 | 30 | 16 | 8 |

These demand and delivery totals matched in both arms and build kinds. Each base run observed one worker and each head run observed two. The instrumented base observed worker 0 on all slots. The instrumented head observed both workers in the four-voice balanced case, worker 0 in `even`, and worker 1 in `odd`. Every run passed per-voice PCM prefill checks and produced, consumed and remaining block accounting. The programmed starvation control produced one partial read and seven empty reads per voice.

The latency build produced the following in-phase sample counts. The smoke runner recomputed P50 and P95 from the raw rows and checked ownership and timing bounds. The warm inactive workers produced no in-phase samples in `idle` and `starved`.

| Case | Samples per arm | Base P50 / P95 (ns) | Head P50 / P95 (ns) |
| --- | ---: | ---: | ---: |
| `balanced-1` | 4 | 9368 / 10820 | 8466 / 10470 |
| `balanced` | 92 | 12062 / 19517 | 6202 / 16621 |
| `even` | 92 | 6513 / 18605 | 6532 / 13596 |
| `odd` | 92 | 6963 / 19687 | 4900 / 12825 |

The process wall time ranged from about 53 to 256 ms per run. Resource readings exercised the sampling code, and the short single trials are functional observations. Windows measurements and repeated resource or timing comparisons require separate runs.
