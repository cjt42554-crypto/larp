"""Recompute the paired idle-policy table from complete six-round matrices."""
from argparse import ArgumentParser
from collections import defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys

ROOT = Path(__file__).resolve().parent
PIN = "3535caa608a11ef59cd2a14df3d3b118c0566f84"
CASES = ("idle", "balanced", "even", "odd")
ROLES = ("current", "inactive")


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def read_tsv(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def validate(home, receipt_dir, platform, raw):
    kit = ROOT.parent / "kit"
    target = "host" if platform == "linux" else "x86_64-pc-windows-gnu"
    name = "head-plain-" + target
    fields = {}
    for role in ROLES:
        path = receipt_dir / role / (name + ".json")
        rec = json.loads(path.read_text())
        assert rec["commit"] == PIN and rec["idle_role"] == role and rec["arm"] == "head"
        assert rec["build_target"] == target and rec["latency_hooks"] is False
        assert rec["upstream_audio_sha256"] == "78c37089f1d18588544e457c872cd9e3ccb4b8817e0ef22a59c192b440c5b530"
        assert rec["compiled_audio_sha256"] == {
            "current": rec["upstream_audio_sha256"],
            "inactive": "cdb0cb5a1e1d4cb2e55b3d063484003295e756541dfca7f37810310b507321f5",
        }[role]
        assert rec["idle_patch_sha256"] == sha(ROOT / "xma-idle-only-inactive.patch")
        assert rec["switch_source_sha256"] == sha(ROOT / "switches.rs")
        assert rec["builder_sha256"] == sha(ROOT / "build-idle.py")
        assert rec["fixture_sha256"] == sha(kit / "active-mono.hex")
        for source, digest in rec["probe_sha256"].items():
            assert sha(kit / source) == digest
        if raw:
            exe = path.with_name(name + (".exe" if platform == "wine" else ""))
            assert sha(exe) == rec["binary_sha256"]
        fields[role] = rec
    for key in ("cargo_lock_sha256", "compiled_probe_sha256", "rustc", "probe_sha256"):
        assert fields["current"][key] == fields["inactive"][key]

    if raw:
        sys.path.insert(0, str(kit))
        import matrix
    data = defaultdict(dict)
    rows = read_tsv(home / platform / "samples.tsv")
    assert len(rows) == 48
    for i, r in enumerate(rows):
        round_no = i // 8 + 1
        scenario = CASES[i % 8 // 2]
        role = ROLES[(i % 2) ^ ((round_no - 1) % 2)]
        assert r["scenario"] == scenario and int(r["round"]) == round_no
        assert int(r["position"]) == i % 2 and r["version"] == role
        assert r["binary_sha256"] == fields[role]["binary_sha256"]
        assert (r["commit"], r["arm"], r["target"]) == (PIN, "head", target)
        assert [int(r[k]) for k in ("ticks", "voices", "contexts", "ring", "batch", "workers")] == [400, 16, 32, 12, 4, 2]
        assert int(r["rate_hz"]) == 48000 and int(r["nominal_period_ns"]) == 10666666
        assert all(r[k] == "false" for k in ("latency_hooks", "period_overridden", "audio_lock"))
        assert r["requested_win_priority"] == "1" and int(r["preflight_pcm_bytes_per_voice"]) == 2048
        assert int(r["demand"]) == (0 if scenario == "idle" else 25600)
        assert int(r["demand"]) == int(r["delivered"]) + int(r["missing"])
        assert 0 <= int(r["underrun_ticks"]) <= int(r["slot_underruns"]) <= int(r["missing"])
        assert int(r["wall_ns"]) >= 4266666666 and int(r["process_cpu_ns"]) >= 0
        assert abs(float(r["process_cpu_pct"]) - 100 * int(r["process_cpu_ns"]) / int(r["wall_ns"])) <= 0.00000051
        if platform == "linux":
            assert 0 <= int(r["smaller"]) <= int(r["larger"]) and int(r["involuntary"]) >= 0
        else:
            assert not {"smaller", "larger", "involuntary"} & r.keys()
        if raw:
            log = (home / platform / f"{round_no:02d}-{scenario}-{role}.log").read_text()
            rebuilt = matrix.verify(log, "head", False)
            switch = [s for s in log.splitlines() if s.startswith("SWITCHES ")]
            assert len(switch) == (platform == "linux")
            if switch:
                rebuilt.update(dict(t.split("=") for t in switch[0].split()[1:]))
            assert rebuilt == {k: v for k, v in r.items() if k not in ("round", "version", "position", "binary_sha256")}
        data[scenario, role][round_no] = r
    return data


def aggregate(data, platform):
    for case in CASES:
        result = dict(platform=platform, scenario=case, pairs=6)
        for role in ROLES:
            rows = list(data[case, role].values())
            assert len(rows) == 6
            for label, key, div in (
                ("process_ms", "process_cpu_ns", 1e6),
                ("cpu_pct_core", "process_cpu_pct", 1),
                ("wall_s", "wall_ns", 1e9),
                ("rss_end_mib", "rss_after_bytes", 1048576),
                ("smaller", "smaller", 1),
                ("larger", "larger", 1),
                ("involuntary", "involuntary", 1),
            ):
                result[role + "_" + label] = (
                    f"{median(float(r[key]) / div for r in rows):.5f}" if key in rows[0] else "NA"
                )
            for key in ("demand", "missing", "underrun_ticks"):
                result[role + "_" + key] = sum(int(r[key]) for r in rows)
        pairs = [(int(data[case, "current"][i]["process_cpu_ns"]), int(data[case, "inactive"][i]["process_cpu_ns"]))
                 for i in range(1, 7)]
        result["cpu_lower_pairs"] = sum(b < a for a, b in pairs)
        result["cpu_equal_pairs"] = sum(b == a for a, b in pairs)
        dd = [(b - a) / 1e6 for a, b in pairs]
        result["paired_cpu_delta_median_ms"] = f"{median(dd):.6f}"
        result["paired_cpu_delta_min_ms"] = f"{min(dd):.6f}"
        result["paired_cpu_delta_max_ms"] = f"{max(dd):.6f}"
        yield result


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=ROOT, help="Directory with linux/ and wine/ sample folders")
    parser.add_argument("--receipts", type=Path, default=ROOT / "receipts")
    parser.add_argument("--raw", action="store_true", help="Also check local raw log files and built executables")
    cfg = parser.parse_args()
    assert __debug__, "Run with Python assertions enabled"
    results = [r for plat in ("linux", "wine")
               for r in aggregate(validate(cfg.home, cfg.receipts, plat, cfg.raw), plat)]
    writer = csv.DictWriter(sys.stdout, fieldnames=list(results[0]), delimiter="\t", lineterminator="\n")
    writer.writeheader()
    writer.writerows(results)
