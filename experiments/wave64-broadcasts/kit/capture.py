#!/usr/bin/env python3
"""Compare all dispatched dwords, preserve error counts and portable per-program hashes."""

import csv, struct, sys
from collections import Counter
from hashlib import sha256
from pathlib import Path
from math import prod
from corpus import cases


def tsv(path):
    with path.open() as f:
        return list(csv.DictReader(f, delimiter="\t"))


def write(path, heading, rows):
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("w") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(heading.split())
        w.writerows(rows)


def material(path):
    data = path.read_bytes()
    return sha256(data).hexdigest()


def compare(root, prefix, expect, words, actual):
    a, e = sha256(), sha256()
    bad = 0
    fail = 0
    sample = "-"
    for seed, want in enumerate(expect):
        assert len(want) == 4 * words
        e.update(want)
        if not actual:
            continue
        data = (root / f"{prefix}.{seed}.bin").read_bytes()
        a.update(data)
        assert len(data) == len(want)
        if data == want:
            continue
        fail += 1
        vals = lambda data: struct.iter_unpack("<I", data)
        for i, ((x,), (y,)) in enumerate(zip(vals(data), vals(want), strict=True)):
            if x != y:
                if sample == "-":
                    sample = f"{seed}/{i}/{x:08x}/{y:08x}"
                bad += 1
    return [fail, bad, sample, e.hexdigest(), a.hexdigest() if actual else "-"]


def capture(source, folder, device, out, reference=None):
    assert device in ("host", "nvidia", "radeon")
    root = folder / "dump"
    status = (folder / "test.log").read_text(errors="replace")
    assert "test result: ok. 1 passed; 0 failed;" in status
    if device != "host":
        expected = (
            "Found device: NVIDIA GeForce RTX 5060"
            if device == "nvidia"
            else "Found device: AMD Ryzen 9 9955HX"
        )
        assert expected in status
    rows = []
    results = tsv(root / "records.tsv")
    same = {
        k: v
        for k, v in cases(source).items()
        if not (device == "nvidia" and v[0]["profile"] != "32")
    }
    assert len(same) == len(results) == len(set(x["case"] for x in results))
    assert set(same) == {x["case"] for x in results}
    assert f"LANE_COUNT {len(same)}" in status
    stats = Counter()
    for r in results:
        key = r["case"]
        meta, dims, seeds = same[key]
        size = int(meta["words"])
        assert (
            r["guest"] == meta["guest"]
            and r["profile"] == meta["profile"]
            and int(r["size"]) == prod(dims)
        )
        assert int(r["count"]) == int(r["ns"]) == 0
        if reference is None:
            expected = [
                (source / "expected" / f"{key}.{n}.bin").read_bytes() for n in range(len(seeds))
            ]
        else:
            expected = [reference(meta, dims, t) for t in seeds]
        dx = root / f"{key}.dxil"
        if int(r["bytes"]):
            assert dx.stat().st_size == int(r["bytes"]) and len(r["blake3"]) == 64
            dxil = material(dx)
            binding = material(root / f"{key}.bind")
            verdict = "ok"
            physical = device != "host"
            stats.update(compiled=1)
        else:
            assert (
                meta["group"] == "implicit"
                and r["blake3"].split("-")[0] in ("constant", "opaque")
                and not dx.exists()
            )
            verdict = r["blake3"]
            dxil = binding = "-"
            physical = False
            stats.update(refused=1)
        counts = compare(root, key, expected, size, physical)
        if physical:
            stats.update(
                dispatches=len(seeds), words=size * len(seeds), failed=counts[0], wrong=counts[1]
            )
        rows.append(
            [
                key,
                verdict,
                r["minimum"],
                r["maximum"],
                r["threads"],
                r["bytes"],
                dxil,
                binding,
                *counts,
            ]
        )
    assert len(list(root.glob("*.bin"))) == stats["dispatches"]
    assert len(list(root.glob("*.dxil"))) == stats["compiled"]
    write(
        out,
        "case translation lo hi threads bytes dxil binding failed wrong first_mismatch expected actual",
        rows,
    )
    print(out.name, dict(stats), flush=True)
    return stats


if __name__ == "__main__":
    a, b, c, d = sys.argv[1:5]
    stats = capture(Path(a), Path(b), c, Path(d))
    if "--allow-baseline-errors" not in sys.argv:
        assert stats["wrong"] == stats["refused"] == 0
