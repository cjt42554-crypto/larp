"""Regenerate the WARP score tables from the saved readbacks and gfx1036 data."""

from collections import Counter, defaultdict
from hashlib import sha256
from itertools import product
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parent
PHYSICAL = ROOT.parent / "physical"
sys.path.insert(0, str(PHYSICAL / "candidate"))
from measure import MODES, diff_class, read_device, read_native, tsv


ROLES = {
    "baseline": ("9e67deae61b30935407fdf248085f8a98af71c78", "148290233088"),
    "candidate": ("fa1f26aed04d583bda40569ad671839b5c8ba22e", "148290233680"),
}
CATEGORIES = ("exact", "nan_bits", "nan_class", "zero_sign", "numeric")
SCORE_FIELDS = ("total", *CATEGORIES, "finite", *(f"finite_{name}" for name in CATEGORIES))


def score(observed, ref, inputs):
    by_shape, combined = defaultdict(Counter), defaultdict(Counter)
    for (shape, case), words in inputs.items():
        for mode, denorm in product(("off", "on"), (0, 3)):
            native = ref[shape, int(mode == "on"), int(shape == "abs-neg-omod-clamp"), denorm, case]
            category = diff_class(native, observed[shape, mode, case])
            for counts in (by_shape[shape, mode, denorm], combined[mode, denorm]):
                counts["total"] += 1
                counts[category] += 1
                if all((word & 0x7f80_0000) != 0x7f80_0000 for word in words):
                    counts["finite"] += 1
                    counts[f"finite_{category}"] += 1
    return by_shape, combined


def verify_scores(tables, inputs, ref):
    shape_scores, totals = {}, {}
    for role, (revision, _) in ROLES.items():
        per_shape, accum = score(tables[role], ref, inputs)
        shape_scores.update({(revision, *key): counts for key, counts in per_shape.items()})
        totals.update({(role, *key): counts for key, counts in accum.items()})

    for table, scores, label in (
        ("reference-score.tsv", shape_scores, ("revision", "shape")),
        ("aggregate.tsv", totals.copy(), ("role",)),
    ):
        for row in tsv(ROOT / table):
            key = (*(row[name] for name in label), row["ieee"], int(row["native_denorm"]))
            expected = scores.pop(key)
            assert all(int(row[field]) == expected[field] for field in SCORE_FIELDS), key
        assert not scores

    for role, denorm, expected in (
        ("baseline", 0, (913, 19, 94, 138, 92)),
        ("candidate", 0, (1118, 0, 0, 138, 0)),
        ("candidate", 3, (979, 0, 0, 100, 177)),
    ):
        result = totals[role, "on", denorm]
        assert result["total"] == len(inputs) == 1256
        assert tuple(result[category] for category in CATEGORIES) == expected


def verify_changes(tables, inputs, ref):
    changes, all_explicit = {}, {}
    unchanged = 0
    for (shape, case), words in inputs.items():
        for mode in MODES:
            key = shape, mode, case
            old, new = (tables[role][key] for role in ROLES)
            if mode != "on":
                assert old == new, key
                unchanged += 1
                continue
            flush, keep = (ref[shape, 1, int(shape == "abs-neg-omod-clamp"), denorm, case] for denorm in (0, 3))
            row = (shape, case, *(f"{word:08x}" for word in (*words, old, new, flush, keep)),
                   diff_class(flush, new), diff_class(keep, new))
            all_explicit[shape, case] = row
            if old != new:
                assert new == flush
                changes[shape, case] = row
    assert unchanged == 2512 and len(changes) == 205

    assert [tuple(row.values()) for row in tsv(ROOT / "changes-on.tsv")] == list(changes.values())
    for row in tsv(ROOT / "witnesses.tsv"):
        assert tuple(row.values()) == all_explicit[row["shape"], row["case"]]


def verify_digests():
    for line in (ROOT / "text.sha256").read_text().splitlines():
        checksum, name = line.split("  ", 1)
        assert sha256((ROOT / name).read_bytes()).hexdigest() == checksum, name
    by_role = {row["role"]: row for row in tsv(ROOT / "job-provenance.tsv")}
    assert set(by_role) == set(ROLES)
    for role, (revision, job) in ROLES.items():
        row = by_role[role]
        assert row["source_sha"] == revision
        url = f"https://github.com/cjt42554-crypto/larp/actions/runs/48300225721/job/{job}"
        assert row["job_url"] == url
        assert (row["adapter"], row["flags"], row["host_wave_min"], row["host_wave_max"]) == ("1414:008c", "0x2", "4", "4")
        assert row["os_build"] == "26100" and row["warp_dll_version"] == row["d3d12_core_version"] == "10.0.26100.33648"
        assert sha256((ROOT / f"{role}-warp.tsv").read_bytes()).hexdigest() == row["readback_sha256"]

    physical = {
        (row["shape"], row["mode"]): row for row in tsv(PHYSICAL / "results/containers.tsv")
        if (row["device"], row["mask"], row["guest_wave"]) == ("amd", "0", "32")
    }
    same = Counter()
    for row in tsv(ROOT / "dxil.tsv"):
        shape, mode, wave = Path(row["shader"]).stem.rsplit("-", 2)
        assert wave == "guest32"
        signature = physical.pop((shape, mode))
        for role in ("base", "candidate"):
            assert row[f"{role}_sha256"] == signature[f"{role}_sha256"]
            assert row[f"{role}_size"] == signature[f"{role}_bytes"]
        identical = row["base_sha256"] == row["candidate_sha256"]
        assert identical == (mode != "on")
        same[identical] += 1
    assert not physical and same == {True: 26, False: 13}


def main():
    verify_digests()
    inputs = {
        (row["shape"], row["case"]): tuple(int(row[word], 16) for word in "abc")
        for row in tsv(PHYSICAL / "candidate/inputs/vectors.tsv")
    }
    ref = read_native(PHYSICAL / "data/native", PHYSICAL / "data/hip.tsv")
    tables = {role: read_device(ROOT / f"{role}-warp.tsv", 0) for role in ROLES}
    verify_scores(tables, inputs, ref)
    verify_changes(tables, inputs, ref)
    print("Native WARP: 3,768 readbacks per revision, 2,512 controls identical, 205 explicit IEEE changes corrected")
    print("Native WARP: recalculated both denorm references, 78 DXIL signatures match physical mask-0 guest32")


if __name__ == "__main__":
    main()
