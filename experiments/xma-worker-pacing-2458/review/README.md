# XMA worker pacing replication review

The second series reproduces the balanced refill improvement and the process CPU cost. It also contains one 96-voice shortfall in the Wine refill observer. That run changes the earlier zero-shortfall statement for the 4/4 refill configuration. The plain and decode-observer copies of the 16- and 96-voice studies delivered every requested block in both series.

## Pacing and resource measurements

Each refill cell contains six matched pairs, split evenly between AB and BA. The table shows the median of the within-pair percentage changes from base to head. All six pairs moved in the same direction for the balanced first and last P95 in every row, in both series.

| Balanced workload | Runtime | First refill P95, original → repeat | Last refill P95, original → repeat | Plain process CPU, original → repeat |
| --- | --- | ---: | ---: | ---: |
| 16 voices, 12/4 | Linux | −45.6% → −42.3% | −46.0% → −45.5% | +10.1% → +16.9% |
| 16 voices, 12/4 | Windows GNU under Wine | −45.1% → −44.8% | −46.1% → −45.1% | +14.3% → +11.7% |
| 96 voices, 4/4 | Linux | −41.3% → −35.0% | −41.1% → −34.9% | +15.6% → +16.8% |
| 96 voices, 4/4 | Windows GNU under Wine | −40.7% → −33.9% | −35.8% → −25.6% | +14.9% → +30.7% |
| 16 voices, 1/1 | Linux | −44.1% → −46.5% | −44.1% → −46.5% | +22.1% → +27.6% |
| 16 voices, 1/1 | Windows GNU under Wine | −43.9% → −45.7% | −43.9% → −45.7% | 0% → 0% |

The 1/1 designs use one replacement block per request and have twelve plain CPU pairs per series. The other CPU rows use six. Wine process CPU remains quantized in 10 ms increments. The plain CPU includes the synthetic consumer and runs without either publication observer. In both series, the decode-only first-publication P95 was slightly higher for balanced slots across the four 12/4 and 4/4 cells. The median paired increase was 0.145–1.250 µs originally and 0.441–3.200 µs on repeat. Decode-only timing starts after the worker has reached the decoder. [All paired metrics](evidence/pacing-metrics.tsv)

For 12/4 and 4/4, the even-only and odd-only workloads had much smaller changes. Across the two series their first P95 changes ranged from −10.3% to +1.1% and last P95 changes from −4.6% to +2.4%. The 1/1 Linux repeat is an exception to that pattern. Its one-owner P95 improved by 29.3% on even slots and 34.6% on odd slots, compared with 8.6% and 4.8% in the original. Wine one-owner 1/1 changes stayed small and even-only P95 rose in both series. The baseline-versus-head comparison includes wake and partitioning changes together.

## Delivery and the repeat shortfall

The 16- and 96-voice plain and decode-observer runs delivered all 20,275,200 requested blocks per series. The original 1/1 plain run set delivered 921,568 of 921,600, with 16 missing on each Wine arm across two late ticks. Its repeat delivered all 921,600. For the separate timed refill probe, the original delivered 10,598,352 of 10,598,400, with all 48 missing from 1/1. The repeat delivered 10,598,034 of 10,598,400, with all 366 missing from the one Wine 4/4 trial. All accepted active blocks paired. Tail publications remained included in both series, with 33,358 originally and 33,318 on repeat. [Coverage](evidence/delivery.tsv)

The repeat trial was Wine 96 voices, even-only, head arm, round 6 with head first. One tick recorded a shortfall on all 96 occupied slots. The recorded totals imply 78 empty reads and 18 one-block deliveries out of four requested per slot. The largest first-slot dispatch lateness in that run was 155 µs against a nominal 10.667 ms period. The latency distribution tracks accepted work, and this delivery event is separate evidence. These synthetic observations describe the in-process ring with its observer and the host schedule. Device playback and native Windows scheduling require separate measurement. [Timed exceptions](evidence/timed-exceptions.tsv)

## Idle and reactivation

With both stock versions idle after disabling the warmed voices, the plain Linux median process CPU rose from 8.076 to 13.268 ms originally and from 8.588 to 14.865 ms on repeat. All six paired Linux deltas were positive in each series. Wine medians remained equal within each series, at 10 ms originally and 20 ms on repeat.

The separate inactive-only policy again drove Linux idle CPU nearly to zero. Its current-to-candidate median moved from 23.771 to 0.023 ms originally and from 33.029 to 0.036 ms on repeat, over about 4.267 s. Both idle decoder threads again showed one voluntary context switch each in the candidate. The Wine candidate reported zero at its 10 ms resolution in both series. Active balanced CPU differences changed across repeats and their paired ranges included both signs. All measured active requests in the policy study were supplied in both series. [Idle policy metrics](evidence/idle-policy.tsv)

After an inactive interval, the median paired warm re-enable P95 increases by placement were 10.1, 15.8 and 11.0 µs originally and 6.8, 11.2 and 10.3 µs on repeat for Linux. Wine increases were 12.1, 15.3 and 22.4 µs originally and 12.2, 37.9 and 9.6 µs on repeat. The order is balanced, even-only and odd-only. The largest observed warm resume sample in the candidate moved from 0.167 to 0.670 ms on Linux and from 1.230 to 0.227 ms under Wine. Those maxima describe individual samples. The cold-first measurements use one sample per process and varied more by placement. [Reactivation metrics](evidence/reactivation.tsv)

Across all audited warm batches in both series, every expected worker was targeted and the opposite worker was untouched in single-owner cases. Three repeat batches logged two claims by the intended worker. The targeted-owner result reproduced. Claim counts reflect scheduling between the two enable commands. [Wake claims](evidence/wake-claims.tsv)

## Inputs and independent replay

The 764 pacing and smoke run keys, hardware setup fields and matched arm orders agree between the two series. All 24 paired build receipts agree on pinned source, harness, lockfile, compiler and fixture fingerprints. Every rebuilt binary has a different SHA-256. The eight reactivation receipts also record a different build CPU set. Other runtime scheduling differences remain possible from these records. [Build identity](evidence/identity.tsv)

Run the standard-library checker with the original public directory and the archived replication directory, or supply the top-level fresh replay output as the second argument. Choose a separate output directory. It reads TSV and JSON records and performs no build or timing run. Each output metric uses the base/head pair within its own series, with original and repeat trial medians retained separately. Idle policy and reactivation table columns named `base` and `head` denote the control and the policy candidate in those experiments.

```sh
python3 -B compare.py /path/to/public /path/to/public/replication --out /path/to/derived
```
