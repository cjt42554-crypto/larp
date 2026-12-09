"""Compare the same library tests in separate opt-127 and opt-255 processes."""

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent


def test_binary():
    events = (json.loads(line) for line in (HERE / "build.json").open())
    return next(Path(e["executable"]) for e in events if e.get("executable")
                and e["target"]["name"] == "larp_shader")


def run_case(test, mask, wine, env):
    output = HERE / "runs" / f"opt{mask}" / test
    output.mkdir(parents=True)
    child = dict(env, LARP_SHADER_OPT=str(mask), HOIST_SUITE_CAPTURE=f"Z:{output}")
    command = [wine, test_binary(), f"emit::buffer_tests::gpu::{test}",
               "--exact", "--nocapture", "--test-threads=1"]
    run = subprocess.run(command, env=child, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace", timeout=35)
    (output / "test.log").write_text(run.stdout)
    assert run.returncode == 0 and "test result: ok. 1 passed;" in run.stdout, (test, mask, output)
    rows = []
    for line in run.stdout.splitlines():
        tag = "HOIST_SUITE\t"
        if tag in line:
            index, actual_mask, size, moved, attempts = map(int, line.split(tag, 1)[-1].split("\t"))
            dxil = output / f"{index:03}.dxil"
            assert actual_mask == mask and index == len(rows) and dxil.stat().st_size == size
            rows.append((dxil, moved, attempts))
    assert rows, (test, mask)
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("wine")
    parser.add_argument("prefix")
    parser.add_argument("dxv")
    args = parser.parse_args()
    env = {k: v for k, v in os.environ.items() if not k.startswith("LARP_")}
    env.update(WINEPREFIX=args.prefix, WINEDEBUG="-all", WINEDLLOVERRIDES="mscoree=d;mshtml=d")
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    cases = (HERE / "tests.txt").read_text().splitlines()
    hashes = {mask: {} for mask in (127, 255)}
    pair_rows = []
    for index, test in enumerate(cases):
        order = (127, 255) if index % 2 == 0 else (255, 127)
        runs = {mask: run_case(test, mask, args.wine, env) for mask in order}
        assert len(runs[127]) == len(runs[255]), test
        for slot, pair in enumerate(zip(runs[127], runs[255])):
            summary = []
            for mask, (path, moved, attempts) in zip((127, 255), pair):
                data = path.read_bytes()
                digest = hashlib.sha256(data).hexdigest()
                hashes[mask].setdefault(digest, path)
                summary.extend((len(data), digest, moved, attempts))
            pair_rows.append((test, slot, *summary))
        print(f"{test}: {len(runs[127])} final containers, two test runs passed", flush=True)

    with (HERE / "pairs.tsv").open("w") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        columns = ("bytes", "sha256", "handles_moved", "finish_attempts")
        writer.writerow(("test", "output", *(f"{c}_{m}" for m in (127, 255) for c in columns)))
        writer.writerows(pair_rows)

    unique = hashes[127] | hashes[255]
    with (HERE / "validation.tsv").open("w") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(("sha256", "bytes", "valid", "diagnostic"))
        for digest, sample in sorted(unique.items()):
            signed = sample.with_name(f"{sample.stem}-signed.dxil")
            run = subprocess.run([args.dxv, "-o", signed, sample], capture_output=True, text=True, timeout=10)
            detail = " ".join((run.stderr + run.stdout).split())
            if run.returncode == 0:
                detail = "-"
            writer.writerow((digest, sample.stat().st_size, int(run.returncode == 0), detail))


if __name__ == "__main__":
    main()
