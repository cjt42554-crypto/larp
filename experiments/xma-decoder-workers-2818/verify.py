#!/usr/bin/env python3
"""Recompute the archived tables from the public trial data, without building or running a probe."""
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile

BASE = "3c34ea6766d01a0a26b62dc8885d373018df0b37"
HEAD = "f4fa1c2935aa227a7937ca6d2d63e1b0e887b33c"
ROOT = Path(__file__).resolve().parent
SUMMARY = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "results"
DATA = SUMMARY / "measurements"
KIT = ROOT / "kit"
sys.dont_write_bytecode = True


def sha(data):
    return hashlib.sha256(data).hexdigest()


def records(path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def source_receipts(data=DATA, builds=SUMMARY / "check-basic/build-sha256.tsv"):
    spec = importlib.util.spec_from_file_location("refill_builder", ROOT / "refill/build_refill.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    builder = (KIT / "build.py").read_text()
    driver = (KIT / "probe.rs").read_text()
    overlay = mod.replace(builder, 'kind = "latency" if args.latency else "plain"', 'kind = "refill"')
    overlay = mod.replace(overlay, '"latency_hooks": args.latency,', '"latency_hooks": False,\n            "refill_hooks": True,')
    expected = {
        "base": (BASE, "c79f64ffe5b439309d00d2ef32eeae444131724f4fac0d5806fea8d04212a430"),
        "head": (HEAD, "e38568719c383077440730c05faeea280f896a264c02902285630ebe57299ff8"),
    }
    build_records = {(r["platform"], r["arm"], r["kind"]): r
                     for r in records(builds)}
    for platform, target in (("linux", "host"), ("wine", "x86_64-pc-windows-gnu")):
        for kind in ("plain", "latency", "refill"):
            paths = ["build.py", "metrics.rs", "probe.rs"]
            if kind != "plain":
                paths.append("timing.rs")
            sources = {k: sha((KIT / k).read_bytes()) for k in paths}
            if kind == "refill":
                sources["build.py"] = sha(overlay.encode())
                sources["probe.rs"] = sha(mod.edit_driver(driver).encode())
                sources["timing.rs"] = sha((ROOT / "refill/refill.rs").read_bytes())
            for arm, (commit, audio) in expected.items():
                rec = json.loads((data / "bin" / f"{arm}-{kind}-{target}.json").read_text())
                assert (rec["commit"], rec["arm"], rec["upstream_audio_sha256"]) == (commit, arm, audio)
                assert rec["build_target"] == target and rec["probe_sha256"] == sources
                assert rec["fixture_sha256"] == sha((KIT / "active-mono.hex").read_bytes())
                assert rec["latency_hooks"] == (kind == "latency")
                assert rec.get("refill_hooks", False) == (kind == "refill")
                if kind == "refill":
                    assert rec["overlay_sha256"] == sha((ROOT / "refill/build_refill.py").read_bytes())
                    assert rec["original_parallel_build_sha256"] == sha(builder.encode())
                    assert rec["original_parallel_probe_sha256"] == sha(driver.encode())
                else:
                    assert build_records[platform, arm, kind]["binary_sha256"] == rec["binary_sha256"]
        for kind in ("plain", "latency"):
            s = records(data / f"smoke-{platform}-{kind}/summary.tsv")
            assert len(s) == 12 and {r["case"] for r in s} == {"idle", "balanced-1", "balanced", "even", "odd", "starved"}
            assert len({(r["case"], r["arm"]) for r in s}) == 12
            for row in s:
                assert row["commit"] == expected[row["arm"]][0] and row["target"] == target
                assert int(row["demand"]) == int(row["delivered"]) + int(row["missing"])
                assert int(row["missing"]) == (30 if row["case"] == "starved" else 0)
    print("Checked the 12 pacing receipts and the 48 smoke records.", flush=True)


def run(path, *args, stdout=None):
    subprocess.run([sys.executable, "-B", ROOT / path, *args], check=True, stdout=stdout)


def compare(source, destination):
    files = sorted(source.glob("*.tsv"))
    assert files, source
    for file in files:
        assert file.read_bytes() == (destination / file.name).read_bytes(), file


def verify(tmp):
    other = SUMMARY
    data = DATA
    source_receipts(data, other / "check-basic/build-sha256.tsv")
    run("audit/audit.py", "summaries", other / "check-basic", "--out", tmp / "basic")
    compare(tmp / "basic", other / "check-basic")
    run("audit/audit.py", "summaries", data, "--out", tmp / "direct")
    for name in ("resources", "delivery", "coverage"):
        assert (tmp / "direct" / f"{name}.tsv").read_bytes() == (tmp / "basic" / f"{name}.tsv").read_bytes()
    run("refill-audit/audit.py", data, "--out", tmp / "refill")
    compare(other / "check-refill", tmp / "refill")
    run("single/check.py", data, tmp / "single")
    compare(tmp / "single", other / "check-single")

    raw=records(other / "check-raw.tsv")
    assert len(raw)==260
    labels={(r["dataset"],r["case"],r["round"],r["arm"]) for r in raw}
    assert len(labels)==260
    print("Recomputed the plain, decode, refill and one-block summaries.")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O to check every assertion")
    with tempfile.TemporaryDirectory() as scratch:
        verify(Path(scratch))
