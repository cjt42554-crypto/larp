"""Validate sample ordering, build identity and per-process paired activation quantiles."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("activation", HERE / "run-resume.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
STAGES = ("cold-first", "prime-other", "warm-first", "resume")
PIN = "3535caa608a11ef59cd2a14df3d3b118c0566f84"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def save(path, rows):
    assert rows
    with path.open("w", newline="", encoding="utf-8") as f:
        output = csv.DictWriter(f, list(rows[0]), delimiter="\t", lineterminator="\n")
        output.writeheader()
        output.writerows(rows)


def verify_builds(data, platform, mode, raw):
    target = "host" if platform == "linux" else "x86_64-pc-windows-gnu"
    shared = {}
    for variant in runner.VARIANTS:
        path = data / "resume-bin" / mode / variant / f"{variant}-{mode}-{target}.json"
        receipt = json.loads(path.read_text())
        assert receipt["commit"] == PIN and receipt["mode"] == mode and receipt["variant"] == variant
        assert receipt["build_target"] == target and receipt["notify_audit"] == (mode == "audit")
        assert receipt["resume_driver_sha256"] == digest(HERE / "resume.rs")
        assert receipt["resume_patch_sha256"] == digest(HERE.parent / "idle" / "xma-idle-only-inactive.patch")
        assert receipt["resume_builder_sha256"] == digest(HERE / "build-resume.py")
        for key, value in receipt["probe_sha256"].items():
            assert value == digest(HERE.parent / "kit" / key)
        assert receipt["pinned_audio_sha256"] == "78c37089f1d18588544e457c872cd9e3ccb4b8817e0ef22a59c192b440c5b530"
        assert receipt["unobserved_audio_sha256"] == {
            "control": receipt["pinned_audio_sha256"],
            "candidate": "cdb0cb5a1e1d4cb2e55b3d063484003295e756541dfca7f37810310b507321f5",
        }[variant]
        if raw:
            assert digest(path.with_suffix("" if platform == "linux" else ".exe")) == receipt["binary_sha256"]
        for field in ("fixture_sha256", "cargo_lock_sha256", "instrumented_driver_sha256", "rustc"):
            assert shared.setdefault(field, receipt[field]) == receipt[field]


def groups(data, platform, mode, raw):
    verify_builds(data, platform, mode, raw)
    audit = mode == "audit"
    home = data / f"resume-{platform}-{mode}"
    rows = iter(load(home / "samples.tsv"))
    records = iter(load(home / "wake-audit.tsv")) if audit else iter(())
    cycles, repeats = (12, 4) if audit else (50, 8)
    for repeat in range(1, repeats + 1):
        for placement, slots in runner.PLACEMENTS.items():
            order = runner.VARIANTS if repeat % 2 else runner.VARIANTS[::-1]
            for pos, variant in enumerate(order, 1):
                metadata = dict(repeat=str(repeat), position=str(pos), variant=variant, placement=placement)
                samples = [next(rows) for _ in range(2 + cycles * 2)]
                wakes = [next(records) for _ in range(cycles + 2)] if audit else []
                for row in samples + wakes:
                    assert metadata.items() <= row.items()
                if raw:
                    path = home / f"{repeat:03}-{placement}-{variant}.log"
                    ss, ww = runner.validate(path.read_text(), variant, placement, cycles, 20, audit)
                    assert [metadata | r for r in ss] == samples
                    assert [metadata | r for r in ww] == wakes
                epochs = [("cold-first", [0]), ("prime-other", [1])]
                epochs += [("warm-first" if not i else "resume", slots if i % 2 == 0 else slots[::-1])
                           for i in range(cycles)]
                offset = 0
                for epoch, (label, owners) in enumerate(epochs, 1):
                    interval = 0 if epoch < 3 else 20000000 + (epoch - 3) * 2659 % 19153 * 1000
                    if audit:
                        claim = wakes[epoch - 1]
                        assert int(claim["epoch"]) == epoch and claim["stage"] == label
                        for owner in (0, 1):
                            assert 0 <= int(claim[f"owner{owner}"]) <= sum(v % 2 == owner for v in owners)
                    for ordinal, slot in enumerate(owners):
                        r = samples[offset]
                        offset += 1
                        assert (r["stage"], int(r["epoch"]), int(r["slot"])) == (label, epoch, slot)
                        assert int(r["ordinal"]) == ordinal and int(r["owner"]) == slot % 2
                        assert int(r["idle_observed_ns"]) >= int(r["idle_requested_ns"]) == interval
                        t = int(r["enable_to_first_pcm_ns"])
                        c = int(r["command_ns"])
                        assert t >= 0 and c >= 0 and r["published_before_return"] == str(t < c).lower()
                assert offset == len(samples)
                yield placement, repeat, variant, samples, wakes
    assert not list(rows) and not list(records)


def quantile(values, p):
    return sorted(values)[(p * len(values) + 99) // 100 - 1]


def compare(args):
    paired, claims, results = [], [], []
    for platform in ("linux", "wine"):
        counts = defaultdict(Counter)
        for place, _, role, _, wakes in groups(args.data, platform, "audit", args.raw):
            for wake in wakes[2:]:
                counts[place, role][int(wake["owner0"]), int(wake["owner1"])] += 1
        for (place, role), counter in counts.items():
            assert sum(counter.values()) == 48
            for (w0, w1), n in sorted(counter.items()):
                claims.append(dict(platform=platform, placement=place, variant=role, owner0=w0, owner1=w1, batches=n))
        per_process = {}
        pooled = defaultdict(list)
        for place, rep, role, samples, _ in groups(args.data, platform, "latency", args.raw):
            for stage in STAGES:
                vals = [int(s["enable_to_first_pcm_ns"]) for s in samples if s["stage"] == stage]
                per_process[place, rep, role, stage] = vals
                pooled[role, place, stage].extend(vals)
        archived = load(args.data / f"resume-{platform}-latency" / "summary.tsv")
        assert len(archived) == len(pooled) == 24
        for row, key in zip(archived, sorted(pooled), strict=True):
            assert (row["variant"], row["placement"], row["stage"]) == key
            vals = pooled[key]
            assert int(row["samples"]) == len(vals)
            for p in (50, 95):
                assert int(row[f"entry_to_first_pcm_p{p}_ns"]) == quantile(vals, p)
            assert int(row["entry_to_first_pcm_max_ns"]) == max(vals)
        for place in runner.PLACEMENTS:
            for stage in STAGES:
                for percentile in (50, 95):
                    before, after = [], []
                    for repeat in range(1, 9):
                        x, y = [per_process[place, repeat, arm, stage] for arm in runner.VARIANTS]
                        assert len(x) == len(y)
                        a, b = quantile(x, percentile), quantile(y, percentile)
                        before.append(a)
                        after.append(b)
                        paired.append(dict(platform=platform, placement=place, stage=stage, rank=percentile,
                                           repeat=repeat, order="AB" if repeat % 2 else "BA", samples_per_arm=len(x),
                                           control_ns=a, candidate_ns=b, delta_ns=b-a))
                    delta = [b - a for a, b in zip(before, after, strict=True)]
                    results.append(dict(platform=platform, placement=place, stage=stage, rank=percentile,
                                        pairs=len(delta), per_process_samples_per_arm=len(x),
                                        control_median_ns=median(before), candidate_median_ns=median(after),
                                        paired_delta_ns=median(delta), min_delta_ns=min(delta), max_delta_ns=max(delta),
                                        ab_delta_ns=median(delta[::2]), ba_delta_ns=median(delta[1::2]),
                                        candidate_lower=sum(d < 0 for d in delta)))
    args.out.mkdir(exist_ok=True, parents=True)
    save(args.out / "claims.tsv", claims)
    save(args.out / "paired.tsv", paired)
    save(args.out / "comparison.tsv", results)
    print("Validated 9,792 activation observations and 1,248 separate audit observations across 144 processes")


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("data", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--raw", action="store_true", help="Also verify the local process logs and executable hashes")
    compare(cli.parse_args())
