# Replay the synthetic FP16 wave readbacks

These tables preserve the original append order across nine scenarios at wave32 and wave64. Each row in `records.tsv` has a zero-based index within its capture and the four original 32-bit words. `buffers.tsv` records each capture's byte length, two header words and SHA-256.

Each original buffer is 65,608 bytes. Its little-endian header contains the attempted record count and the overflow flag. Each completed record occupies 16 bytes. The remainder consists of zero words from the unused 4,096-entry allocation and the 64-byte guard. The exporter checks every trailing byte and verifies an exact byte-for-byte round trip before writing either table.

Point the verifier at the existing directory containing `histogram-wave32.tsv` and `histogram-wave64.tsv`.

```sh
python3 -B replay.py verify ../results --self-test
```

The standard-library verifier reconstructs each full buffer in memory, checks its original SHA-256, then compares its complete bucket counts against the published sparse histogram. It verifies 18 buffers, 264 ordered records, and 24 populated buckets. The self-test changes one hit count, swaps two distinct records without changing the histogram, and changes one published bucket. Each change must be rejected.

Given the original authorized synthetic capture directory, the `export` command can regenerate the TSV files. It expects the `diagnostics-32-gpu` and `diagnostics-64-gpu` layouts from the append fixture.

```sh
python3 -B replay.py export ./original-captures ./results
```
