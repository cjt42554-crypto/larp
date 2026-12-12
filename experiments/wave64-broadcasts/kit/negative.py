#!/usr/bin/env python3
"""Challenge the data checks with disposable perturbations, independently of the seal."""

import contextlib
import io
from pathlib import Path
import shutil
import tempfile

import verify
import pairs
from capture import tsv


def reject(name, check):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            check()
    except (AssertionError, ValueError):
        print("rejected", name)
        return
    raise AssertionError(f"missed perturbation {name}")


def change(table, checker, label, field, mutate, predicate=lambda row: True):
    path = verify.R / (table + ".tsv")
    original = path.read_text()
    rows = original.splitlines()
    keys = rows[0].split("\t")
    i = keys.index(field)
    j = next(n for n in range(1, len(rows)) if predicate(dict(zip(keys, rows[n].split("\t")))))
    cells = rows[j].split("\t")
    before = cells[i]
    cells[i] = mutate(before)
    assert before != cells[i]
    rows[j] = "\t".join(cells)
    path.write_text("\n".join(rows) + "\n")
    try:
        reject(label, checker)
    finally:
        path.write_text(original)


def run():
    if not __debug__:
        raise RuntimeError("Do not run with -O")
    # The healthy checks must succeed before any rejection counts.
    verify.audit_readbacks()
    verify.verify_native()
    verify.check_suites()
    original = verify.R
    try:
        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp) / "results"
            shutil.copytree(original, copy)
            verify.R = copy
            change(
                "observed-0",
                verify.originals,
                "altered dword",
                "dword_runs",
                lambda x: ("f" if x[0] != "f" else "0") + x[1:],
            )
            change(
                "errors",
                verify.audit_readbacks,
                "wrong lane",
                "first_seed_word_got_want",
                lambda x: "0/9999/" + "/".join(x.split("/")[2:]),
            )
            change(
                "counts",
                verify.audit_readbacks,
                "invented pass",
                "wrong",
                lambda x: "0",
                lambda row: int(row["wrong"]) > 0,
            )
            change(
                "delta",
                verify.audit_readbacks,
                "wrong byte count",
                "net_bytes",
                lambda x: str(1 + int(x)),
            )
            change(
                "cpu/order",
                verify.verify_native,
                "missing translations",
                "iterations",
                lambda x: str(int(x) - 1),
            )
            change(
                "windows-tests",
                verify.check_suites,
                "changed test outcome",
                "nvidia/combined",
                lambda x: "F",
                lambda row: row["nvidia/updated"] == "P",
            )
            data = tsv(copy / "clock" / "final.tsv")
            baseline = pairs.statistics(data)
            assert baseline
            data[0]["change_ticks"] = data[0]["change_ticks"].rsplit(",", 1)[0]
            reject("missing pair", lambda: pairs.statistics(data))
    finally:
        verify.R = original


if __name__ == "__main__":
    run()
