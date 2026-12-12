#!/usr/bin/env python3
"""Independent release executables. Place paired observations in neighboring short batches."""

from pathlib import Path
import sys, subprocess as sp, csv, os, tempfile, hashlib
from capture import tsv, write


def bench(source, directory, binaries, cpu, output):
    labels = ("correct", "fused")
    expected = {arm: tsv(directory / f"all-{arm}-host" / "dump/records.tsv") for arm in labels}
    fixtures = tsv(source / "fixtures.tsv")
    assert len(fixtures) == 1696
    # Mix families without relying on the standard library's random stream.
    order = sorted(
        range(len(fixtures)), key=lambda i: hashlib.sha256(fixtures[i]["id"].encode()).digest()
    )
    blocks = [order[i : i + 32] for i in range(0, len(order), 32)]
    output.mkdir()
    values = []
    env = os.environ.copy()
    for key in (
        "PROBE_GPU",
        "PROBE_REVERSE",
        "PROBE_MAX32",
        "LARP_HOST_MAX_WAVE",
        "LARP_HOST_NVIDIA",
        "LARP_SHADER_OPT",
        "LARP_HOST_FLOAT",
    ):
        env.pop(key, None)
    for r in range(12):
        changes = {}
        for pos, block in enumerate(blocks):
            tasks = block[::-1] if (r // 2) % 2 else block
            with tempfile.TemporaryDirectory(dir=output) as tmp:
                path = Path(tmp).resolve()
                table = path / "input.tsv"
                with table.open("w") as f:
                    w = csv.DictWriter(
                        f, fieldnames=list(fixtures[0]), delimiter="\t", lineterminator="\n"
                    )
                    w.writeheader()
                    for i in tasks:
                        w.writerow(fixtures[i] | {"iterations": 12})
                for arm in labels if (r + pos) % 2 == 0 else labels[::-1]:
                    folder = path / arm
                    folder.mkdir()
                    env.update(PROBE_RESULTS=str(folder), PROBE_COST="1", PROBE_FIXTURES=str(table))
                    stmt = [
                        "taskset",
                        "-c",
                        str(cpu),
                        binaries / (arm + "-all-nativeopt"),
                        "--ignored",
                        "--exact",
                        "emit::partial_wave_tests::generated_lane_programs",
                        "--test-threads=1",
                        "--nocapture",
                    ]
                    run = sp.run(
                        stmt,
                        env=env,
                        cwd=folder,
                        capture_output=True,
                        text=True,
                        check=True,
                        timeout=90,
                    )
                    assert "test result: ok. 1 passed; 0 failed;" in run.stdout
                    assert f"LANE_COUNT {len(tasks)}" in run.stdout + run.stderr
                    for i, record in zip(tasks, tsv(folder / "records.tsv"), strict=True):
                        ref = expected[arm][i]
                        assert record["case"] == ref["case"] and record["blake3"] == ref["blake3"]
                        assert int(record["count"]) == 12 and int(record["ns"]) > 0
                        changes[arm, i] = int(record["ns"])
        assert len(changes) == 2 * len(order)
        values.append(changes)
        print(r, *(sum(changes[k, i] for i in order) for k in labels), flush=True)
    write(
        output / "batches.tsv",
        "id position iterations " + " ".join(f"{a}_{i}" for i in range(12) for a in labels),
        [[i, p, 12, *[v[k, i] for v in values for k in labels]] for p, i in enumerate(order)],
    )


if __name__ == "__main__":
    bench(*[Path(x).resolve() for x in sys.argv[1:4]], int(sys.argv[4]), Path(sys.argv[5]))
