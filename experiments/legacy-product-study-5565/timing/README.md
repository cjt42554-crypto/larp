# Paired legacy multiply chain timings

Each of two acquisitions contains **112 completed runs, 430,080 timed dispatch pairs and 6,720 case readbacks** across four studies. The clean correction and the integer-input guard both fix the sampled negative zeros. On the 256-step signed and mixed chains the correction takes about 12.2% less GPU time than that earlier guard on the Radeon, but still takes about 40.1% more time than the uncorrected base. The RTX results go the other way versus base. These are synthetic chain timings. See the [numerical checks and assembly](../README.md) for their scope.

## Direct comparison of the candidate

Each range spans the three program medians for 256 dependent steps in signed×signed, signed×unsigned and unsigned×signed chains. Times come from queue timestamps. A positive change means the right arm took longer.

| Left → candidate | Radeon first | Radeon rebuild | RTX first | RTX rebuild |
| --- | ---: | ---: | ---: | ---: |
| Original | +40.104 to +40.108% | +40.109 to +40.115% | −6.069 to −5.891% | −6.312 to −6.005% |
| Candidate | −0.001 to 0.000% | −0.001 to +0.002% | 0.000% | 0.000% |
| Product-bit prototype | +0.001 to +0.002% | −0.002 to +0.004% | 0.000% | 0.000% |
| Two-source guard | −12.200 to −12.196% | −12.199 to −12.197% | −6.037 to −5.861% | −6.070 to −5.887% |

[First results](results/final-program.tsv) and [independent repeat](repeat/final/programs.tsv) include every root-aggregated result and both directions. [Individual cases](results/final-case.tsv) retain root and group count. The first attempted repeat of the final series briefly shared the RTX with a separate correctness check. I excluded the entire 16-run series, reran both adapters in isolation and included only that replacement.

## Earlier comparisons

The first two studies establish the source guard and floating alternatives. The [third study](results/specialized-program.tsv) tests minimum-based and mixed signedness variants. On the three Radeon chains, the mixed bit variant and the bit prototype come within 0.29 percentage points of one another. The mixed variant pays up to 1.1% extra on the RTX in the [repeat](repeat/specialized/programs.tsv). The performance numbers do not justify widening the production predicate.

Each entry is the range of **three program medians** for `ss-256`, `su-256` and `us-256`. Positive numbers mean the right arm took longer. Each program median includes two roots, two dispatch sizes and both directions. Exact case results and order breakdowns are linked below.

| Trial | Left → right | Radeon | RTX |
| --- | --- | ---: | ---: |
| First series | base → integer | +59.573 to +59.578% | 0.000 to +0.035% |
| First series | base → guarded | +59.714 to +59.716% | 0.000 to +0.012% |
| First series | base → direct | 0.000 to +0.002% | −0.029 to 0.000% |
| First series | base → cross | +139.176 to +139.191% | −0.012 to +0.018% |
| First series | integer → guarded | +0.093 to +0.097% | −0.024 to +0.024% |
| Product series | base → source | +59.568 to +59.573% | −0.012 to 0.000% |
| Product series | base → bits | +40.098 to +40.108% | −6.064 to −5.885% |
| Product series | base → float | +39.971 to +39.976% | −6.159 to −5.871% |
| Product series | source → bits | −12.197 to −12.196% | −6.149 to −5.905% |
| Product series | source → float | −12.281 to −12.279% | −6.205 to −5.919% |
| Product series | bits → float | −0.096 to −0.094% | 0.000% |

For those three 256-stage programs, the program medians for the identical-arm control are within 0.004 percentage points of zero on the Radeon and within 0.024 points on the RTX. The Radeon product-form versus base median changes by at most 0.016 percentage points between directions for those programs. The RTX direction gap reaches 0.223 points in the product-form versus base comparisons. The summaries expose these gaps and the within-round order medians. Across all program depths, the largest absolute identical-arm program median is 0.300 percentage points on the Radeon and 0.024 points on the RTX across the two series. The small differences in the table have to be read against the appropriate control and spread. [First series by program](results/legacy-bench-program.tsv) · [first series by case](results/legacy-bench-case.tsv) · [product series by program](results/legacy-product-program.tsv) · [product series by case](results/legacy-product-case.tsv)

## Evidence and scope

| Reference | Comparisons in forward series | Runs | Timing pairs | Case readback records |
| --- | ---: | ---: | ---: | ---: |
| [First series](reference/legacy-bench/runs.tsv) | 8 | 32 | 122,880 | 1,920 |
| [Product series](reference/legacy-product/runs.tsv) | 7 | 28 | 107,520 | 1,680 |
| [Specialized](reference/specialized/runs.tsv) | 9 | 36 | 138,240 | 2,160 |
| [Candidate](reference/final/runs.tsv) | 4 | 16 | 61,440 | 960 |

- Each comparison uses both physical PCI adapter identities, `1002:13c0` and `10de:2d59`. The runner reports guest widths 64 and 32 and timestamp queue frequencies 100 MHz and 1 GHz, respectively. Those are timestamp units. The records do not measure core clock or executed subgroup width.
- The audited fixture has 15 programs, two root sets and dispatches of 4,096 and 16,384 groups of 64 threads. Every run contains 60 readback records and 64 measured pairs per case following 12 warm-up pairs excluded by the harness. `pass` is the root index passed as the initial order flag, so the exact expected row keys and alternating order follow from the fixture. Each case's recorded digest agrees across all arms, rounds and adapters in its bundle.
- Collection checks the actual scratch batch receipts against the specified sequence and reads the completion marker and readback records from each device log. The sanitized bundle preserves the raw `pairs.tsv` bytes and the matching typed adapter/readback lines. `runs.tsv` records both raw arm roles, their positions in the forward and reverse rounds, and SHA-256 values for the two portable per-run files. Only those safe fields are retained. The portable verifier checks the planned order, captured row order, coverage, timestamps, the cross-run readback digests and both file hashes. It cannot independently establish process chronology or recheck the original device log after export. The readback word buffers are outside this timing audit.
- Each rebuilt run preserves its own two tick columns and original run manifest. The other seven fields of each timing row and the readback files matched the corresponding first capture. [repeat.py](repeat.py) reconstructs all second-run rows using that shared structure and checks the original timing and readback hashes and summary tables. It consumes none of the first capture's duration fields.

## Reproduce the review

Run with Python 3.10 or later and the standard library. From this directory, verify the copied references and reproduce the tables.

```sh
python3 -B audit.py verify reference/legacy-bench
python3 -B audit.py verify reference/legacy-product
python3 -B audit.py verify reference/specialized
python3 -B audit.py verify reference/final
python3 -B repeat.py
python3 -B audit.py summary reference/legacy-product
python3 -B audit.py summary reference/legacy-bench --detail case
python3 -B audit.py aligned reference/legacy-product base bits --gpu radeon
python3 -B audit.py self-test reference/legacy-product
```

See [reproduce.sh](../reproduce.sh) for a new capture of all four studies. The packaged [program summaries](results/) contain full precision to six decimal places. Use [audit.py](audit.py) with a new capture directory to produce the equivalent first-run bundle. [Rebuilt first study](repeat/legacy-bench/programs.tsv) and [rebuilt product study](repeat/legacy-product/programs.tsv).

`t1` uses the series in file order. `t2` uses reverse series order and reverses each comparison's arm roles. The analysis swaps the `t2` tick columns and inverts its `AB`/`BA` labels before calculating `100 × (right_ticks − left_ticks) / left_ticks` for each within-run pair. Medians and inclusive quartiles use those paired percentages. Case rows pool 128 pairs over both rounds and retain root and group. Program rows pool 512 pairs over both rounds, roots and groups. Aligned rows join equal fixture coordinates across rounds for inspection. Each row retains both within-run contrasts. The two rounds are separate acquisitions.

The in-memory mutation runs reject missing or duplicated timing rows, an inverted pair order, reordered group blocks, a bad queue rate, an omitted run, an omitted readback, a changed readback digest and reversed batch order. They also verify that reversing arm roles changes both column order and the order label. [First series mutation receipt](results/legacy-bench-mutations.txt) · [product series mutation receipt](results/legacy-product-mutations.txt)
