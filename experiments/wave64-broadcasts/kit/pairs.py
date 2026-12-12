#!/usr/bin/env python3
"""Lossless paired GPU timings. Preserve order, clock rate and every measured duration."""

from functools import lru_cache
from pathlib import Path
import sys, struct
from statistics import median
from collections import defaultdict
from capture import tsv, write

ADAPTER = {"nvidia": "10de:2d59", "radeon": "1002:13c0"}


@lru_cache(None)
def first_words(oracle):
    data = oracle.read_bytes()
    assert len(data) == 2 * 132 * 4
    return [struct.unpack_from("<128I", data, i * 528 + 16) for i in (0, 1)]


@lru_cache(None)
def fnv(words, groups):
    h = 0xCBF29CE484222325
    for _ in range(groups):
        for v in words:
            h = ((h ^ v) * 0x100000001B3) & ((1 << 64) - 1)
    return f"{h:016x}"


def check_readbacks(root, path, card, sizes):
    names = {r["program"] for r in tsv(root / "guest/sources.tsv")}
    log = (path / "run.log").read_text()
    lines = (path / "reads.txt").read_text().splitlines()
    assert "test result: ok. 1 passed; 0 failed;" in log
    assert len(lines) == len(names) * len(sizes) * 2 + 1
    assert lines[0].startswith("adapter=" + ADAPTER[card] + " flags=0x0 requested_wave=32 ")
    got = {}
    for row in lines[1:]:
        data = dict(v.split("=", 1) for v in row.split()[1:])
        k, j, g = data["program"], int(data["root_set"]), int(data["groups"])
        assert (
            k in names and j in (0, 1) and g in sizes and int(data["words_per_variant"]) == 128 * g
        )
        assert (k, j, g) not in got
        words = first_words(root / "guest" / (k + ".oracle"))[j]
        assert data["hash"] == fnv(words, g), (k, j, g)
        got[k, j, g] = data["hash"]
    return got


def pack(root, series, orders, n, out):
    records = []
    samples = []
    for trial in range(n):
        for card in ADAPTER:
            inv = trial % 4 in (1, 2)
            reverse = bool(trial % 2)
            a, b = orders[::-1] if inv else orders
            path = root / "runs" / f"{series}-{trial}-{card}-{a}-{b}"
            read = check_readbacks(root, path, card, [512, 2048])
            hist = defaultdict(list)
            for row in tsv(path / "pairs.tsv"):
                k, j, g = row["program"], int(row["root"]), int(row["groups"])
                key = k, j, g
                assert key in read
                first = j ^ int(reverse)
                ix = int(row["pair"])
                assert first == int(row["pass"]) and ix == len(hist[key]) < 32
                assert row["order"] == ("BA" if (first + ix) % 2 else "AB")
                c, h, hz = int(row["a_ticks"]), int(row["b_ticks"]), int(row["hz"])
                assert min(c, h) >= 0 and hz > 0
                if inv:
                    c, h = h, c
                hist[key].append((c, h, hz))
            assert len(hist) == len(read) == 96
            for k, j, g in sorted(hist):
                data = hist[k, j, g]
                assert len(data) == 32
                hz_set = {v[2] for v in data}
                (hz,) = hz_set
                control = ",".join(str(r[0]) for r in data)
                head = ",".join(str(r[1]) for r in data)
                first_is_head = j ^ int(reverse) ^ int(inv)
                records.append(
                    [
                        card,
                        trial,
                        int(inv),
                        int(reverse),
                        k,
                        j,
                        g,
                        first_is_head,
                        hz,
                        8 if series in ("batch", "sustained") else 1,
                        control,
                        head,
                        read[k, j, g],
                    ]
                )
    write(
        out,
        "device round inverted reverse program root groups candidate_first hz dispatch_count base_ticks change_ticks reference_fnv",
        records,
    )
    print(
        series,
        len(records) * 32,
        "pairs, checked",
        2 * 128 * sum(row[6] for row in records),
        "readback words",
    )


def statistics(rows):
    cell = defaultdict(list)
    for row in rows:
        a, b = [list(map(int, row[f].split(","))) for f in ("base_ticks", "change_ticks")]
        assert len(a) == len(b) == 32 and min(a + b) >= 0
        hz = int(row["hz"])
        overall, focus = row["program"].rsplit("-", 1)
        tag = row["device"], overall, int(focus), int(row["groups"])
        metric = lambda k: 1e6 * median(k) / hz / int(row["dispatch_count"])
        good = [(pos, x, y) for pos, (x, y) in enumerate(zip(a, b, strict=True)) if x and y]
        if len(good) < 30:
            raise ValueError("Too few nonzero pairs in a cell")
        ratios = [(y / x - 1) * 100 for _, x, y in good]
        i = int(row["candidate_first"])
        # Store both pipeline launch orders and each full sample separately.
        by_order = lambda order: median((y / x - 1) * 100 for pos, x, y in good if pos % 2 == order)
        cell[tag].append(
            (
                metric([x for _, x, y in good]),
                metric([y for _, x, y in good]),
                median(ratios),
                by_order(i),
                by_order(1 - i),
                32 - len(good),
            )
        )
    records = []
    for tag, obs in sorted(cell.items()):
        columns = list(zip(*obs))
        a, b, delta, cfirst, hfirst = [median(q) for q in columns[:5]]
        spread = columns[2]
        records.append(
            [
                *tag,
                len(obs),
                sum(columns[5]),
                *[f"{x:.6f}" for x in (a, b, delta, min(spread), max(spread), cfirst, hfirst)],
            ]
        )
    return records


def summarize(path):
    write(
        path.with_name(path.stem + "-summary.tsv"),
        "device kind steps groups cells invalid_pairs base_us change_us paired_pct min_pct max_pct base_first_pct change_first_pct",
        statistics(tsv(path)),
    )


if __name__ == "__main__":
    base, s, a, b, n, d = sys.argv[1:]
    pack(Path(base), s, [a, b], int(n), Path(d))
    summarize(Path(d))
