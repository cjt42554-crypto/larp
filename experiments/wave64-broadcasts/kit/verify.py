#!/usr/bin/env python3
"""Audit the supplied tables with Python 3.11+ and its standard library."""

from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import median
import sys, struct, re
from capture import tsv
import corpus, fixtures, dots, masked, pairs, inplace, workloads

ROOT = Path(__file__).resolve().parents[1]
R = ROOT / "results"


def keyed(path, key):
    rows = tsv(path)
    result = {r[key]: r for r in rows}
    assert len(rows) == len(result), path
    return result


def seals():
    inventory = {}
    for line in (ROOT / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        f = ROOT / name
        assert name not in inventory and f.resolve().is_relative_to(ROOT) and not f.is_symlink()
        assert sha256(f.read_bytes()).hexdigest() == digest, name
        inventory[name] = digest
    files = {
        f.relative_to(ROOT).as_posix()
        for f in ROOT.rglob("*")
        if f.is_file() and f.name != "SHA256SUMS" and "__pycache__" not in f.parts
    }
    assert set(inventory) == files, files ^ set(inventory)
    print(len(files), "files match the manifest")


def originals():
    answers = {}
    for shard in range(4):
        for rec in tsv(R / f"observed-{shard}.tsv"):
            key = rec["sha256"]
            assert key not in answers and int(key[0], 16) // 4 == shard
            result = bytearray()
            for chunk in rec["dword_runs"].split():
                number, _, count = chunk.partition("*")
                assert len(number) == 8 and 0 < int(count or 1) <= 16384
                result += struct.pack("<I", int(number, 16)) * int(count or 1)
            assert sha256(result).hexdigest() == key
            answers[key] = bytes(result)
    return answers


def expected_rows(group):
    path = R / group
    source = corpus.cases(path)
    if group == "full":
        generators = corpus.GENERATORS
    else:
        mod = {"masked": masked, "dots": dots}[group]
        generators = {group: mod.inputs}
    index = 0
    for tag, provide in generators.items():
        for family, wave, profile, shape, code, roots, count in provide():
            key = family + "-" + "x".join(map(str, shape)) + "-" + str(wave) + str(profile)
            if group == "full":
                key = tag + "--" + key
            m, dims, rs = source[key]
            assert (
                m["family"] == family and tag == m["group"] and shape == dims and list(roots) == rs
            )
            assert sha256(("\n".join(code) + "\n").encode()).hexdigest() == m["assembly_sha256"]
            truth = []
            for args in roots:
                if group == "full":
                    want = corpus.expected(tag, family, shape, wave, args)
                else:
                    want = mod.reference(family, shape, wave, args)
                assert len(want) == int(m["words"])
                truth.extend(want)
            yield index, key, m, struct.pack(f"<{len(truth)}I", *truth)
            index += 1
    assert index == len(source)


def compare(actual, expected, words):
    assert len(actual) == len(expected)
    failures = set()
    bad = 0
    first = None
    for k, ((a,), (e,)) in enumerate(
        zip(struct.iter_unpack("<I", actual), struct.iter_unpack("<I", expected), strict=True)
    ):
        if a != e:
            i, j = divmod(k, words)
            failures.add(i)
            bad += 1
            if first is None:
                first = f"{i}/{j}/{a:08x}/{e:08x}"
    return len(failures), bad, first


def audit_readbacks():
    answers = originals()
    issues = keyed(R / "errors.tsv", "error")
    seen = set()
    assert set(answers) == {i["actual"] for i in issues.values()}
    totals = {}
    containers = keyed(R / "containers.tsv", "sha256")
    used = set()
    checks = Counter()
    for group in ("full", "masked", "dots"):
        shaders = tsv(R / group / "translations.tsv")
        outcomes = {card: keyed(R / group / (card + ".tsv"), "id") for card in ("nvidia", "radeon")}
        for idx, key, meta, truth in expected_rows(group):
            x = shaders[idx]
            assert (
                x["id"] == str(idx)
                and x["case"] == key
                and x["expected"] == sha256(truth).hexdigest()
            )
            for label, container in tuple(x.items())[4:]:
                if container.startswith("!"):
                    assert re.fullmatch("!(constant|opaque)-[0-9]+", container)
                    continue
                assert container in containers
                used.add(container)
            for card, table in outcomes.items():
                if card == "nvidia" and meta["profile"] == "64":
                    assert str(idx) not in table
                    continue
                row = table[str(idx)]
                for label, status in row.items():
                    if label == "id":
                        continue
                    bucket = totals.setdefault((group, label, card), Counter())
                    bucket.update(programs=1)
                    if status == "-":
                        assert x[label].startswith("!")
                        bucket.update(refused=1)
                        continue
                    assert x[label] in containers
                    n = int(meta["roots"])
                    w = int(meta["words"])
                    bucket.update(accepted=1, dispatches=n, words=w * n)
                    assert len(truth) == w * n * 4
                    if status == "=":
                        continue
                    err = issues[status]
                    assert status not in seen
                    seen.add(status)
                    assert (err["group"], err["id"], err["arm"], err["device"]) == (
                        group,
                        str(idx),
                        label,
                        card,
                    )
                    f, bad, first = compare(answers[err["actual"]], truth, w)
                    assert (
                        str(f) == err["failed"]
                        and str(bad) == err["wrong"]
                        and first == err["first_seed_word_got_want"]
                    )
                    bucket.update(failed=f, wrong=bad)
        assert idx + 1 == len(shaders)
        for d in tsv(R / "delta.tsv"):
            if d["group"] != group:
                continue
            delta = {}
            k = Counter()
            for s in shaders:
                if d["maxwave"] != "all" and not s["case"].endswith(d["maxwave"]):
                    continue
                a, b = s[d["base"]], s[d["change"]]
                state = lambda q: q.startswith("!")
                if state(a) and state(b):
                    k.update(refused_both=1)
                elif state(a):
                    k.update(gained=1)
                elif state(b):
                    k.update(lost=1)
                elif a == b:
                    k.update(identical=1)
                else:
                    delta[s["case"]] = int(containers[b]["bytes"]) - int(containers[a]["bytes"])
            assert int(d["net_bytes"]) == sum(delta.values()) and int(d["changed"]) == len(delta)
            for name in ("refused_both", "gained", "lost", "identical"):
                assert int(d[name]) == k[name]
            for side, op in [("smallest", min), ("largest", max)]:
                assert d[side + "_case"] == (op(delta, key=delta.get) if delta else "-")
                assert int(d[side + "_delta"]) == (op(delta.values()) if delta else 0)
    assert seen == issues.keys() and used == containers.keys()
    for row in tsv(R / "counts.tsv"):
        key = row["group"], row["arm"], row["device"]
        result = totals.pop(key)
        for k in ("programs", "accepted", "refused", "dispatches", "words", "failed", "wrong"):
            assert result[k] == int(row[k]), (key, k)
        if row["arm"] in (
            "combined",
            "correct",
            "first",
            "fused",
            "integrated",
            "plain",
            "repaired",
        ):
            assert not result["refused"] and not result["wrong"]
        checks.update(result)
    assert not totals
    print(
        len(containers),
        "containers,",
        len(issues),
        "mismatch records,",
        checks["dispatches"],
        "readback digests accounted for",
    )
    return checks


def verify_native():
    p = R / "cpu"
    t = tsv(R / "full/translations.tsv")
    # All comparisons exclude input programs a compiler refused.
    rows = tsv(p / "order.tsv")
    assert len(rows) == 98
    labels = sorted(set(r["arm"] for r in rows))
    arms = {a: tsv(p / (a + ".tsv")) for a in labels}
    for pos in range(7):
        assert Counter(r["arm"] for r in rows if int(r["position"]) == pos) == Counter(
            {k: 2 for k in labels}
        )
    for r in rows:
        data = arms[r["arm"]]
        assert len(data) == len(t)
        assert sum(int(x["iterations"]) for x in data) == int(r["iterations"])
        assert sum(int(x["ns_" + r["block"]]) for x in data) == int(r["total_ns"])
    trace = 0
    for r in tsv(p / "summary.tsv"):
        a, b, g = r["base"], r["change"], r["group"]
        indices = []
        for i, x in enumerate(t):
            if int(arms[a][i]["iterations"]) == 0 or int(arms[b][i]["iterations"]) == 0:
                continue
            if g == "same" and x[a] != x[b] or g == "changed" and x[a] == x[b]:
                continue
            if g.startswith("cap") and not x["case"].endswith(g[-2:]):
                continue
            indices.append(i)
        assert len(indices) == int(r["programs"])
        total = lambda k, j: (
            sum(int(arms[k][i][f"ns_{j}"]) / int(arms[k][i]["iterations"]) for i in indices) / 1e6
        )
        check_summary(r, [total(a, j) for j in range(14)], [total(b, j) for j in range(14)])
        trace += 1
    groups = dict(all=list(range(len(t))))
    groups.update(
        entered=[i for i, x in enumerate(t) if x["correct"] != x["first"]],
        skipped=[i for i, x in enumerate(t) if x["correct"] == x["first"]],
        one_publication=[i for i, x in enumerate(t) if x["first"] != x["fused"]],
        first_only=[i for i, x in enumerate(t) if x["correct"] != x["first"] == x["fused"]],
    )
    modes = []
    for j in range(8):
        q = tsv(p / f"modes-{j}.tsv")
        assert len(q) == 6 * len(t)
        block = Counter()
        for pos, x in enumerate(q):
            i = int(x["id"])
            assert int(x["iterations"]) == 5 and int(x["permutation"]) == (pos % 6 + i + j) % 6
            assert i == (len(t) - 1 - pos // 6 if j % 2 else pos // 6)
            for arm in ("correct", "first", "fused"):
                block[arm, i] += int(x[arm])
        modes.append({k: v / 30 for k, v in block.items()})
    q = tsv(p / "batches.tsv")
    assert [int(x["position"]) for x in q] == list(range(len(t))) and len(
        {x["id"] for x in q}
    ) == len(t)
    batches = [
        {
            (a, int(x["id"])): int(x[f"{a}_{j}"]) / int(x["iterations"])
            for a in ("correct", "fused")
            for x in q
        }
        for j in range(12)
    ]
    for blocks, name in ((modes, "modes"), (batches, "batches")):
        for x in tsv(p / f"{name}-summary.tsv"):
            ids = groups[x["group"]]
            total = lambda a: [sum(d[a, i] for i in ids) / 1e6 for d in blocks]
            assert len(ids) == int(x["programs"])
            check_summary(x, total(x["base"]), total(x["change"]))
            trace += 1
    print(trace, "translation time summaries checked")
    return trace


def check_summary(row, a, b):
    diffs = [100 * (v / u - 1) for u, v in zip(a, b, strict=True)]
    calculated = dict(
        base_ms=median(a),
        change_ms=median(b),
        paired_pct=median(diffs),
        min_pct=min(diffs),
        max_pct=max(diffs),
    )
    if "forward_pct" in row:
        calculated.update(forward_pct=median(diffs[:7]), reverse_pct=median(diffs[7:]))
    for k, v in calculated.items():
        assert f"{v:.4f}" == row[k], (row, k, v)


def check_suites():
    statuses = tsv(R / "windows-tests.tsv")
    by = Counter()
    for x in tsv(R / "windows.tsv"):
        arm = x["arm"]
        key = x["device"] + "/" + arm
        base = x["device"] + (
            "/updated" if arm in ("integrated", "updated", "guard-fix", "combined") else "/main"
        )
        result = Counter(row[key] for row in statuses)
        assert (
            result["P"] == int(x["passed"])
            and result["I"] == int(x["ignored"])
            and result["F"] == int(x["failed"])
        )
        for row in statuses:
            if row[base] != "-":
                assert row[key] == row[base], (key, row["test"])
            else:
                assert row[key] != "F"
        by[key] += 1
    for c in ("nvidia", "radeon"):
        assert by[c + "/combined"] == by[c + "/updated"] == 1
    pins = {r["arm"]: r for r in tsv(R / "commits.tsv")}
    for arm, rec in pins.items():
        if rec["patch"] == "-":
            continue
        assert rec["patch_base"] in pins and (ROOT / "patches" / rec["patch"]).is_file()
    for r in tsv(R / "linux.tsv"):
        assert r["failed"] == r["added_messages"] == "0"
    for r in tsv(R / "focused.tsv"):
        assert int(r["failed"]) == int(r["arm"] == "guard-red")
    print(len(by), "complete Windows runs compared by test name")


def gpu_references():
    # Cache FNV independently computed from the two vector recurrences.
    reference = {}
    for grid in ("clock", "short", "alias-final"):
        mod = inplace if grid == "alias-final" else workloads
        for info in tsv(R / grid / "sources.tsv"):
            name = info["program"]
            k, n = name.rsplit("-", 1)
            n = int(n)
            src = mod.source(k, n)
            assert sha256(("\n".join(src) + "\n").encode()).hexdigest() == info["source"]
            buf = b""
            for idx, seed in enumerate(fixtures.SEEDS):
                words = tuple(mod.oracle(k, n, seed))
                reference[grid, name, idx] = words
                buf += struct.pack("<132I", *seed, *words)
            assert sha256(buf).hexdigest() == info["oracle"]
    return reference


def check_gpu():
    reference = gpu_references()
    shaders = {}
    for row in tsv(R / "gpu-containers.tsv"):
        grid, label, device, program = [row[k] for k in ("grid", "arm", "device", "program")]
        assert (grid, program, 0) in reference
        shaders[grid, label, device, program] = row
    assert len(shaders) == 432
    for (g, arm, dev, prog), x in shaders.items():
        if g == "alias-final":
            assert int(x["barriers"]) == int(x["group_uav"]) == 1
        if g == "clock" and arm == "combined":
            assert x["dxil"] == shaders[g, "fused", dev, prog]["dxil"]
            if prog.startswith("control-"):
                assert x["dxil"] == shaders[g, "correct", dev, prog]["dxil"]
    verify = tsv(R / "gpu-checks.tsv")
    assert len(verify) == 480
    for x in verify:
        k = x["grid"], x["program"], int(x["root"])
        assert pairs.fnv(reference[k], int(x["groups"])) == x["fnv"]
    total = 0
    for grid, label, trials in [
        ("clock", "final", 12),
        ("clock", "transfer", 8),
        ("clock", "batch", 6),
        ("short", "relaxed", 6),
        ("short", "policy", 6),
        ("short", "sustained", 6),
        ("short", "direct", 6),
    ]:
        raw = tsv(R / grid / (label + ".tsv"))
        assert len(raw) == trials * 2 * 96
        cells = set()
        for r in raw:
            j, g, t = int(r["root"]), int(r["groups"]), int(r["round"])
            name, d = r["program"], r["device"]
            assert int(r["dispatch_count"]) == (8 if label in ("batch", "sustained") else 1)
            assert 0 <= t < trials and j in (0, 1) and g in (512, 2048) and d in pairs.ADAPTER
            inv = int(t % 4 in (1, 2))
            rev = t % 2
            assert (int(r["inverted"]), int(r["reverse"]), int(r["candidate_first"])) == (
                inv,
                rev,
                j ^ inv ^ rev,
            )
            assert pairs.fnv(reference[grid, name, j], g) == r["reference_fnv"]
            cells.add((d, t, name, j, g))
        assert len(cells) == len(raw)
        summaries = tsv(R / grid / (label + "-summary.tsv"))
        assert [list(x.values()) for x in summaries] == [
            list(map(str, x)) for x in pairs.statistics(raw)
        ]
        total += len(raw) * 32
    print(total, "timestamp pairs and all reference hashes checked")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run this verifier without -O")
    if "--draft" not in sys.argv:
        seals()
    audit_readbacks()
    verify_native()
    check_suites()
    if "--skip-gpu-times" not in sys.argv:
        check_gpu()
    print("OK")
