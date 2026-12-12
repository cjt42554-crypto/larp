#!/usr/bin/env python3
from pathlib import Path
import subprocess as sp, os, sys, csv
from capture import tsv
import build


def replace(s, x, y):
    assert s.count(x) == 1, x
    return s.replace(x, y)


def setup(checkout, output):
    em = build.EM
    overlay = output / "isolated"
    (overlay / em / "lower").mkdir(parents=True)
    src = checkout / em
    code = (src / "lower.rs").read_text()
    target = """                if wave == 64
                    && host_uses_wave32()"""
    code = replace(code, target, target + "\n                    && TEST_BROADCAST_MODE.get() != 0")
    start = "                    first_reads = Some(Box::new(FirstReads::new(&mut s, group, p)));"
    code = replace(code, start, "                    TEST_BROADCAST_USED.set(true);\n" + start)
    code += """
thread_local! {
    pub(super) static TEST_BROADCAST_MODE: std::cell::Cell<usize> = const { std::cell::Cell::new(2) };
    pub(super) static TEST_BROADCAST_USED: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
}
"""
    (overlay / em / "lower.rs").write_text(code)
    state = (src / "lower/first.rs").read_text()
    state = replace(
        state,
        "deferred: FinalRead::plan(p),",
        "deferred: if super::TEST_BROADCAST_MODE.get() == 2 { FinalRead::plan(p) } else { None },",
    )
    (overlay / em / "lower/first.rs").write_text(state)
    path = "partial_wave_tests.rs"
    (overlay / em / path).write_text(
        (src / path).read_text() + "\n" + Path(__file__).with_name("modes.rs").read_text()
    )
    os.environ["LANE_OVERLAY"] = str(overlay)
    build.build(checkout, output, "modes", "nativeopt")


def run(dest, source, directory, cpu):
    exp = [
        tsv(directory / f"all-{a}-host" / "dump/records.tsv") for a in ("correct", "first", "fused")
    ]
    for n in range(8):
        out = dest / f"round-{n}"
        env = os.environ.copy()
        env.update(
            PROBE_FIXTURES=str(source / "fixtures.tsv"), PROBE_RESULTS=str(out), PROBE_ROUND=str(n)
        )
        if not out.exists():
            out.mkdir()
            with (out / "test.log").open("w") as log:
                sp.run(
                    [
                        "taskset",
                        "-c",
                        cpu,
                        dest / "modes-nativeopt",
                        "--exact",
                        "--ignored",
                        "--test-threads=1",
                        "--nocapture",
                        "emit::partial_wave_tests::local_mode_cost",
                    ],
                    env=env,
                    stdout=log,
                    stderr=sp.STDOUT,
                    check=True,
                    timeout=420,
                )
        log = (out / "test.log").read_text()
        assert "paired_cases=1696" in log and "test result: ok. 1 passed; 0 failed;" in log
        used = 0
        records = list(csv.reader((out / "hashes.tsv").open(), delimiter="\t"))
        assert sorted(int(r[0]) for r in records) == list(range(1696))
        for row in records:
            i = int(row[0])
            assert [x[i]["blake3"] for x in exp] == row[1::2], exp[0][i]["case"]
            assert row[2] == "0" and row[4] == row[6]
            used += int(row[4])
        print(n, "paths", used, flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "build":
        setup(Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
    else:
        run(*[Path(x).resolve() for x in sys.argv[2:5]], sys.argv[5])
