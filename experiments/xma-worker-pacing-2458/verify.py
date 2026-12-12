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

BASE = "0605797f0bc087caba53f2f2488270c45a0731d1"
HEAD = "3535caa608a11ef59cd2a14df3d3b118c0566f84"
MERGE_TREE = "224873eec900696e41a30a1d3e755596e57258ef"
ROOT = Path(__file__).resolve().parent
DATA = ROOT / "measurements"
KIT = ROOT / "kit"
IDLE = ROOT / "idle"
sys.dont_write_bytecode = True


def sha(data):
    return hashlib.sha256(data).hexdigest()


def records(path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def source_receipts(data=DATA, builds=ROOT / "audit/evidence/build-sha256.tsv"):
    spec = importlib.util.spec_from_file_location("refill_builder", ROOT / "refill/build_refill.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    builder = (KIT / "build.py").read_text()
    driver = (KIT / "probe.rs").read_text()
    overlay = mod.replace(builder, 'kind = "latency" if args.latency else "plain"', 'kind = "refill"')
    overlay = mod.replace(overlay, '"latency_hooks": args.latency,', '"latency_hooks": False,\n            "refill_hooks": True,')
    expected = {
        "base": (BASE, "ed7f37edb62afc105ec6deb561621a0323ad8963984978aef462a012fffa42f2"),
        "head": (HEAD, "78c37089f1d18588544e457c872cd9e3ccb4b8817e0ef22a59c192b440c5b530"),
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


def checks():
    tests = records(IDLE / "test-names.tsv")
    expected = {(HEAD, "current", "no"): 27, (HEAD, "current", "yes"): 28,
                (HEAD, "inactive", "no"): 29, (HEAD, "inactive", "yes"): 30,
                (MERGE_TREE, "current", "no"): 30, (MERGE_TREE, "inactive", "no"): 32,
                (MERGE_TREE, "inactive", "yes"): 33}
    seen = {}
    for name, flags in (("native", ["no", "yes"]), ("wine", ["no"])):
        rows = records(IDLE / f"{name}-tests.tsv")
        assert len(rows) == len(expected) * len(flags)
        keys = set()
        for r in rows:
            key = (r["tree"], r["policy"], r["lifecycle"])
            assert r["diagnostics"] in flags
            keys.add((key, r["diagnostics"]))
            assert seen.setdefault(key, r["audio_sha256"]) == r["audio_sha256"]
            assert [int(r[k]) for k in ("passed", "failed", "ignored")] == [expected[key], 0, 0]
            items = {t["audio_test"] for t in tests if (t["tree"], t["policy"], t["lifecycle"]) == key}
            assert len(items) == expected[key]
        assert len(keys) == len(rows)
    assert len(tests) == sum(expected.values())
    probes = records(IDLE / "challenges.tsv")
    assert len(probes) == 5
    for r in probes[:2]:
        assert r["audio_sha256"] == seen[HEAD, "inactive", "yes"]
        assert r["processes"] == "128" and r["result"] == "passed"
    assert {r["change"] for r in probes[2:] if r["result"] == "rejected"} == {
        "fixed-timer", "missing-token", "park-drained"}
    print("Checked 21 functional suite receipts and the five challenge outcomes.", flush=True)


def run(path, *args, stdout=None):
    subprocess.run([sys.executable, "-B", ROOT / path, *args], check=True, stdout=stdout)


def compare(source, destination):
    files = sorted(source.glob("*.tsv"))
    assert files, source
    for file in files:
        assert file.read_bytes() == (destination / file.name).read_bytes(), file


def tables(tmp):
    run("audit/audit.py", "summaries", ROOT / "audit/evidence", "--out", tmp / "basic")
    compare(tmp / "basic", ROOT / "audit/evidence")
    run("audit/audit.py", "summaries", DATA, "--out", tmp / "direct")
    for name in ("resources", "delivery", "coverage"):
        assert (tmp / "direct" / f"{name}.tsv").read_bytes() == (tmp / "basic" / f"{name}.tsv").read_bytes()
    run("refill-audit/audit.py", DATA, "--out", tmp / "refill")
    compare(ROOT / "refill-audit/evidence", tmp / "refill")
    run("single/check.py", DATA, tmp / "single")
    compare(tmp / "single", ROOT / "single")
    with (tmp / "policy.tsv").open("w") as f:
        run("idle/summarize.py", stdout=f)
    assert (tmp / "policy.tsv").read_bytes() == (IDLE / "summary.tsv").read_bytes()
    run("resume/compare.py", DATA, tmp / "resume")
    compare(ROOT / "resume/evidence", tmp / "resume")
    print("The reconstructed tables agree byte-for-byte.", flush=True)



def replication(tmp):
    other = ROOT / "replication"
    data = other / "measurements"
    policy = other / "policy"
    receipts = {}
    for parent, copy in ((DATA, data), (IDLE / "receipts", policy / "receipts")):
        paths = {f.relative_to(parent) for f in parent.rglob("*.json")}
        assert paths == {f.relative_to(copy) for f in copy.rglob("*.json")}
        for path in sorted(paths):
            a, b = (json.loads((p / path).read_text()) for p in (parent, copy))
            delta = {k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}
            permitted = {"binary_sha256"}
            if path.parts[0] == "resume-bin":
                permitted.add("build_affinity")
            assert delta <= permitted, (path, delta)
            receipts[copy / path] = b["binary_sha256"]
    assert len(receipts) == len(set(receipts.values())) == 24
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
    with (tmp / "policy.tsv").open("w") as f:
        run("idle/summarize.py", "--home", policy, "--receipts", policy / "receipts", stdout=f)
    assert (tmp / "policy.tsv").read_bytes() == (other / "check-idle.tsv").read_bytes()
    run("resume/compare.py", data, tmp / "resume")
    compare(other / "check-resume", tmp / "resume")
    print("The fresh build receipts and reconstructed tables agree.", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Use an interpreter with assertions enabled")
    manifest = ROOT / "SHA256SUMS"
    if manifest.is_file():
        for line in manifest.read_text().splitlines():
            digest, name = line.split("  ", 1)
            assert (ROOT / name).resolve().is_relative_to(ROOT)
            assert sha((ROOT / name).read_bytes()) == digest, name
    source_receipts()
    checks()
    with tempfile.TemporaryDirectory() as tmp:
        tables(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        replication(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        run("review/compare.py", ROOT, ROOT / "replication", "--out", Path(tmp))
        compare(ROOT / "review/evidence", Path(tmp))
    run("episode/check.py")
