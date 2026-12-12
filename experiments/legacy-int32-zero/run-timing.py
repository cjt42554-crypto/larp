"""Collect two counterbalanced batches of synthetic translation timings."""
import argparse
from pathlib import Path
import csv
import os
import re
import subprocess as sp
from tempfile import TemporaryDirectory
from analyze import summarize

TEST = "emit::buffer_tests::gpu::compare::translation"
FIELDS = ("pair", "order", "version", "profile", "translations", "elapsed_ns", "dxil_bytes")


def measure(command, env, cwd):
    result = sp.run(command, env=env, cwd=cwd, timeout=90,
                    stdout=sp.PIPE, stderr=sp.STDOUT, check=True)
    text = result.stdout.decode(errors="replace")
    rows = re.findall(r"BENCH (amd|nvidia) (\d+) (\d+) (\d+)", text)
    if [r[0] for r in rows] != ["amd", "nvidia"] or "test result: ok. 1 passed;" not in text:
        raise ValueError("expected exactly one completed test and two measured profiles")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("fix", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--wine", type=Path)
    parser.add_argument("--cpu", type=int)
    args = parser.parse_args()
    if args.wine:
        prefix = os.environ.get("WINEPREFIX")
        if not prefix or not (Path(prefix) / "system.reg").is_file():
            parser.error("use an initialized isolated WINEPREFIX")
    if args.cpu is not None:
        if not hasattr(os, "sched_setaffinity") or args.cpu not in os.sched_getaffinity(0):
            parser.error("choose an available Linux logical CPU")
        os.sched_setaffinity(0, {args.cpu})
    env = os.environ.copy()
    for variable in ("LARP_TEST_EXPORT", "LARP_HOST_FLOAT"):
        env.pop(variable, None)
    args.output.mkdir()
    prefix = [str(args.wine.resolve())] if args.wine else []
    flags = ["--test-threads=1", "--nocapture", "--ignored", "--exact", TEST]
    with TemporaryDirectory() as tmp:
        for filename, start in (("matched-bench.tsv", "AB"), ("reversed-bench.tsv", "BA")):
            with (args.output / filename).open("x", newline="", encoding="ascii") as stream:
                w = csv.writer(stream, delimiter="\t", lineterminator="\n")
                w.writerow(FIELDS)
                for pair in range(1, 17):
                    order = start if pair % 2 else start[::-1]
                    for arm in order:
                        version = "stock" if arm == "A" else "fix"
                        exe = getattr(args, version).resolve()
                        for row in measure([*prefix, str(exe), *flags], env, tmp):
                            w.writerow([pair, order, version, *row])
                        stream.flush()
    with (args.output / "timing.tsv").open("x", encoding="ascii", newline="") as stream:
        summarize(args.output, stream)


if __name__ == "__main__":
    main()
