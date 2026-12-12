#!/usr/bin/env python3
"""A position-balanced native translation experiment on a single logical CPU."""

from pathlib import Path
import os, subprocess as sp, sys
from collections import Counter
from capture import tsv, write
from corpus import cases

ARMS = ("correct", "fused", "main", "parent", "kept", "first", "withkept")
HERE = Path(__file__).resolve().parent


def design():
    # Odd-order Williams design. Mirror rows and reverse the case traversal.
    base = (0, 1, 6, 2, 5, 3, 4)
    for i in (0, 4, 1, 5, 2, 6, 3):
        seq = [ARMS[(v + i) % 7] for v in base]
        yield seq, False
    for i in (2, 6, 3, 0, 4, 1, 5):
        seq = [ARMS[(v + i) % 7] for v in base]
        yield seq[::-1], True


def confirm():
    seq = list(design())
    for position in range(len(ARMS)):
        assert Counter(x[position] for x, _ in seq) == Counter({a: 2 for a in ARMS})
    assert Counter((a, b) for x, _ in seq for a, b in zip(x, x[1:])) == Counter(
        {(a, b): 2 for a in ARMS for b in ARMS if a != b}
    )


def run(binaries, source, out, cpu):
    confirm()
    ref = cases(source)
    baseline = {}
    out.mkdir(exist_ok=True)
    (out / "runs").mkdir(exist_ok=True)
    for k, (seq, reverse) in enumerate(design()):
        env = os.environ.copy()
        env.pop("PROBE_REVERSE", None)
        if reverse:
            env["PROBE_REVERSE"] = "1"
        for n, arm in enumerate(seq):
            name = f"{k:02}-{n}-{arm}"
            destination = out / "runs" / name
            if not destination.exists():
                exe = binaries / (arm + "-all-nativeopt")
                sp.run(
                    [
                        "taskset",
                        "-c",
                        str(cpu),
                        "bash",
                        HERE / "run.sh",
                        exe,
                        source,
                        destination,
                        "cost",
                    ],
                    env=env,
                    stdout=sp.DEVNULL,
                    check=True,
                )
            assert "test result: ok. 1 passed; 0 failed;" in (destination / "test.log").read_text()
            rows = tsv(destination / "dump/records.tsv")
            assert [x["case"] for x in rows] == (list(ref)[::-1] if reverse else list(ref))
            for x in rows:
                key = arm, x["case"]
                digest = x["blake3"]
                assert baseline.setdefault(key, digest) == digest
                assert (int(x["bytes"]) == 0) == (int(x["count"]) == 0) == (int(x["ns"]) == 0)
            print(
                name,
                sum(int(r["count"]) for r in rows),
                sum(int(r["ns"]) for r in rows),
                flush=True,
            )
    write(
        out / "order.tsv",
        "round position arm reversed",
        [
            [k, n, arm, int(rev)]
            for k, (seq, rev) in enumerate(design())
            for n, arm in enumerate(seq)
        ],
    )


if __name__ == "__main__":
    run(*[Path(p) for p in sys.argv[1:4]], int(sys.argv[4]))
