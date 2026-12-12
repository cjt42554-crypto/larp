# Stereo comparison across two acquisitions

Each acquisition used 384 processes, split evenly between the plain and publication-observer probes. Demand and delivery count both probes. Pairing and tail counts apply only to the observer. A late tick here means dispatch was at least one nominal period late.

| Series | Demand | Delivered | Missing | Paired requests | Paired blocks | Blocks published in tail | Late ticks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [First](../four/factor.tsv) | 27,033,600 | 27,033,600 | 0 | 3,379,200 | 13,516,800 | 42,789 | 0 |
| [Rebuild](../repeat/factor.tsv) | 27,033,600 | 27,033,600 | 0 | 3,379,200 | 13,516,800 | 42,807 | 0 |

## Reading the tables

Each change is the median of 12 paired percent differences, with the number of pairs where the candidate was lower in parentheses. The first and last publication metrics use per-process P95s. Process CPU comes from separate plain processes. The two order columns each show the paired percent medians for the six candidate-first pairs followed by the six candidate-second pairs, separated by a slash. The two captures stay separate throughout.

Absolute values, ties, interactions and smaller strata remain available in the [first](../four/analysis/contrasts.tsv) and [rebuild](../repeat/analysis/contrasts.tsv) tables. A zero comparator has no defined percentage. Separate timing and counter probes are described in the [study](../README.md).

## Both changes (D vs A)

| Endpoint | Platform | Voices | First | Rebuild | First by order | Rebuild by order |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| First-block P95 | Linux | 16 | -60.6% (12/12) | -58.8% (12/12) | -58.8% / -62.5% | -55.7% / -60.3% |
| First-block P95 | Linux | 96 | -65.6% (12/12) | -64.4% (12/12) | -60.8% / -68.6% | -69.0% / -59.6% |
| First-block P95 | Wine | 16 | -57.5% (12/12) | -61.4% (12/12) | -59.5% / -51.0% | -65.2% / -54.2% |
| First-block P95 | Wine | 96 | -68.6% (12/12) | -63.5% (12/12) | -69.4% / -66.7% | -62.0% / -64.5% |
| Last-block P95 | Linux | 16 | -60.6% (12/12) | -61.6% (12/12) | -59.9% / -61.5% | -60.3% / -61.9% |
| Last-block P95 | Linux | 96 | -56.6% (12/12) | -55.7% (12/12) | -53.4% / -56.8% | -55.7% / -56.8% |
| Last-block P95 | Wine | 16 | -65.9% (12/12) | -68.3% (12/12) | -69.0% / -46.4% | -68.7% / -68.3% |
| Last-block P95 | Wine | 96 | -61.7% (12/12) | -55.4% (12/12) | -62.7% / -61.7% | -55.4% / -53.5% |
| Process CPU | Linux | 16 | -2.9% (8/12) | +5.0% (5/12) | +7.2% / -5.5% | -6.9% / +15.2% |
| Process CPU | Linux | 96 | -5.3% (7/12) | -7.2% (8/12) | -5.3% / -6.6% | -12.4% / -0.5% |
| Process CPU | Wine | 16 | -20.0% (8/12) | -20.0% (7/12) | -8.3% / -25.0% | +10.0% / -24.3% |
| Process CPU | Wine | 96 | -27.6% (12/12) | -31.4% (12/12) | -31.0% / -24.0% | -26.7% / -33.3% |

## Second worker with the stock decoder (B vs A)

| Endpoint | Platform | Voices | First | Rebuild | First by order | Rebuild by order |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| First-block P95 | Linux | 16 | -44.7% (12/12) | -41.5% (12/12) | -28.0% / -51.2% | -29.7% / -45.7% |
| First-block P95 | Linux | 96 | -52.0% (11/12) | -48.3% (11/12) | -55.9% / -44.0% | -49.8% / -46.0% |
| First-block P95 | Wine | 16 | -43.3% (9/12) | -35.1% (7/12) | -50.6% / -41.1% | -37.5% / -18.7% |
| First-block P95 | Wine | 96 | -44.8% (12/12) | -38.1% (12/12) | -47.4% / -39.3% | -39.7% / -34.4% |
| Last-block P95 | Linux | 16 | -45.1% (10/12) | -45.8% (12/12) | -44.1% / -51.0% | -45.3% / -46.6% |
| Last-block P95 | Linux | 96 | -38.1% (12/12) | -34.8% (11/12) | -40.4% / -37.1% | -34.8% / -35.3% |
| Last-block P95 | Wine | 16 | -43.5% (10/12) | -42.3% (10/12) | -44.0% / -42.9% | -42.3% / -42.1% |
| Last-block P95 | Wine | 96 | -33.5% (11/12) | -30.4% (12/12) | -37.1% / -32.9% | -32.5% / -24.4% |
| Process CPU | Linux | 16 | +17.2% (1/12) | +30.4% (0/12) | +12.2% / +22.1% | +19.6% / +34.0% |
| Process CPU | Linux | 96 | +22.8% (0/12) | +28.3% (2/12) | +22.8% / +28.0% | +33.5% / +17.7% |
| Process CPU | Wine | 16 | +25.0% (0/12) | +22.5% (2/12) | +25.0% / +12.5% | +31.0% / +10.0% |
| Process CPU | Wine | 96 | +15.5% (0/12) | +6.5% (1/12) | +13.0% / +22.6% | +3.1% / +6.7% |

## Second worker with the AVX2 decoder (D vs C)

| Endpoint | Platform | Voices | First | Rebuild | First by order | Rebuild by order |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| First-block P95 | Linux | 16 | -39.2% (11/12) | -42.0% (9/12) | -41.4% / -28.6% | -20.6% / -42.0% |
| First-block P95 | Linux | 96 | -50.1% (11/12) | -48.9% (11/12) | -46.1% / -57.6% | -48.9% / -50.1% |
| First-block P95 | Wine | 16 | -32.5% (11/12) | -22.6% (9/12) | -27.4% / -39.1% | -28.9% / -22.6% |
| First-block P95 | Wine | 96 | -45.4% (12/12) | -37.7% (11/12) | -49.3% / -41.7% | -38.7% / -37.3% |
| Last-block P95 | Linux | 16 | -39.7% (10/12) | -41.8% (11/12) | -43.4% / -33.6% | -34.5% / -42.5% |
| Last-block P95 | Linux | 96 | -45.1% (11/12) | -45.7% (11/12) | -39.8% / -49.8% | -45.7% / -46.0% |
| Last-block P95 | Wine | 16 | -40.3% (10/12) | -41.4% (10/12) | -37.1% / -40.9% | -40.2% / -41.7% |
| Last-block P95 | Wine | 96 | -37.4% (11/12) | -34.9% (10/12) | -47.4% / -36.1% | -32.2% / -35.3% |
| Process CPU | Linux | 16 | +33.9% (0/12) | +34.4% (2/12) | +34.2% / +26.7% | +41.6% / +31.8% |
| Process CPU | Linux | 96 | +21.4% (2/12) | +30.3% (0/12) | +21.5% / +21.4% | +19.5% / +38.5% |
| Process CPU | Wine | 16 | +33.3% (0/12) | +33.3% (1/12) | +33.3% / +0.0% | +50.0% / +33.3% |
| Process CPU | Wine | 96 | +13.4% (0/12) | +25.0% (1/12) | +13.4% / +12.7% | +18.1% / +27.5% |

## AVX2 with one worker (C vs A)

| Endpoint | Platform | Voices | First | Rebuild | First by order | Rebuild by order |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| First-block P95 | Linux | 16 | -34.8% (11/12) | -31.4% (11/12) | -37.4% / -30.4% | -26.0% / -32.6% |
| First-block P95 | Linux | 96 | -39.2% (10/12) | -24.7% (11/12) | -42.0% / -32.2% | -21.8% / -29.5% |
| First-block P95 | Wine | 16 | -44.7% (10/12) | -53.8% (12/12) | -18.6% / -56.4% | -53.8% / -53.6% |
| First-block P95 | Wine | 96 | -41.8% (11/12) | -47.9% (12/12) | -41.8% / -41.8% | -52.8% / -30.0% |
| Last-block P95 | Linux | 16 | -33.6% (12/12) | -33.7% (12/12) | -35.7% / -33.1% | -33.6% / -35.1% |
| Last-block P95 | Linux | 96 | -24.7% (10/12) | -19.3% (11/12) | -24.7% / -25.9% | -18.1% / -19.9% |
| Last-block P95 | Wine | 16 | -47.0% (8/12) | -47.9% (10/12) | -14.2% / -48.6% | -48.1% / -47.8% |
| Last-block P95 | Wine | 96 | -33.7% (11/12) | -29.4% (11/12) | -33.7% / -41.8% | -36.5% / -22.1% |
| Process CPU | Linux | 16 | -21.0% (11/12) | -19.7% (11/12) | -17.9% / -25.2% | -15.6% / -20.2% |
| Process CPU | Linux | 96 | -21.4% (11/12) | -32.1% (12/12) | -21.4% / -18.8% | -31.9% / -33.2% |
| Process CPU | Wine | 16 | -25.0% (10/12) | -40.0% (12/12) | -25.0% / -33.9% | -36.7% / -40.0% |
| Process CPU | Wine | 96 | -40.0% (12/12) | -40.0% (12/12) | -40.0% / -36.7% | -43.3% / -40.0% |

## AVX2 with two workers (D vs B)

| Endpoint | Platform | Voices | First | Rebuild | First by order | Rebuild by order |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| First-block P95 | Linux | 16 | -28.1% (10/12) | -28.0% (9/12) | -30.6% / -25.2% | -21.6% / -31.7% |
| First-block P95 | Linux | 96 | -34.0% (10/12) | -37.5% (11/12) | -15.7% / -48.9% | -38.4% / -36.1% |
| First-block P95 | Wine | 16 | -34.3% (9/12) | -53.4% (10/12) | -37.6% / -34.3% | -56.6% / -37.6% |
| First-block P95 | Wine | 96 | -50.9% (12/12) | -47.5% (12/12) | -43.5% / -54.7% | -47.2% / -48.9% |
| Last-block P95 | Linux | 16 | -29.2% (10/12) | -28.2% (10/12) | -29.9% / -26.7% | -26.7% / -29.0% |
| Last-block P95 | Linux | 96 | -32.1% (9/12) | -32.1% (11/12) | +3.6% / -45.5% | -32.2% / -31.8% |
| Last-block P95 | Wine | 16 | -44.2% (9/12) | -47.5% (10/12) | -45.7% / -42.2% | -48.3% / -44.4% |
| Last-block P95 | Wine | 96 | -42.5% (11/12) | -37.1% (11/12) | -41.1% / -42.5% | -34.2% / -39.9% |
| Process CPU | Linux | 16 | -19.2% (10/12) | -18.4% (12/12) | -13.7% / -22.1% | -18.4% / -17.4% |
| Process CPU | Linux | 96 | -31.5% (11/12) | -20.7% (12/12) | -31.5% / -28.6% | -29.5% / -19.2% |
| Process CPU | Wine | 16 | -25.0% (12/12) | -20.0% (10/12) | -20.0% / -29.2% | -22.6% / -20.0% |
| Process CPU | Wine | 96 | -40.5% (12/12) | -35.4% (12/12) | -42.5% / -37.5% | -32.1% / -35.4% |
