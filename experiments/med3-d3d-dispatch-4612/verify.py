"""Reconstruct the captured lane TSVs and check the reported D3D12 behavior offline."""
import argparse
import csv
from hashlib import sha256
from io import StringIO
from itertools import product
from pathlib import Path
import re

from generate_guest import CASES

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
REVISIONS = {
    "base": "9e67deae61b30935407fdf248085f8a98af71c78",
    "d2": "d2a832c2823b5bc3e89e78c1a4511b95309e3ef5",
}
DEVICES = {"amd": ("1002:13c0", 64), "nv": ("10de:2d59", 32)}
WAVES = (32, 64)
CONTROLS = (0, 1, 2, 3, 0x80000000, 0x80000001)
NANS = (0x7f812345, 0xff823456)
NUMERIC = (0xbf800000, 0x3f800000, 0x40000000)
POS = ("first", "middle", "last")
READ_SHAPES = {"sgpr-read", "sgpr-both", "initial-read", "merged-both", "loop-both"}
DISPATCH_PREFIX = ("guest_wave", "shape", "position", "nan", "sgpr_input", "ieee_bit", "a", "b", "c")
LANE_COLUMNS = DISPATCH_PREFIX + ("lane", "word", "mode_read")
COMPACT_COLUMNS = DISPATCH_PREFIX + ("pattern", "word", "mode_read")
HEX_WORD = re.compile(r"[0-9a-f]{8}")


def encode_tsv(columns, rows):
    out = StringIO()
    writer = csv.writer(out, delimiter="\t", lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8")


def table(path):
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t"))


def dispatch_inputs():
    for index, position in enumerate(POS):
        for nan, word in product(NANS, CONTROLS):
            f32 = list(NUMERIC)
            f32[index] = nan
            yield (position, f"{nan:08x}", f"{word:08x}", str(word & 1), *[f"{x:08x}" for x in f32])
    for word in CONTROLS:
        yield ("finite", "00000000", f"{word:08x}", str(word & 1), *[f"{x:08x}" for x in NUMERIC])


def compile_status(path):
    rows = table(path)
    keys = [(int(row["guest_wave"]), row["shape"]) for row in rows]
    assert keys == list(product(WAVES, CASES)), path
    for key, row in zip(keys, rows, strict=True):
        if key[1] in READ_SHAPES:
            assert row["translation"] == "failed" and re.fullmatch(
                r'Unsupported \{ offset: [0-9]+, what: "s_getreg_b32" \}', row["details"]
            ), (path, key)
        else:
            assert row["translation"] == "ok" and re.fullmatch(r"[0-9]+ bytes", row["details"]), (path, key)
    return dict(zip(keys, rows, strict=True))


def expected_dispatches(status):
    for (wave, shape), row in status.items():
        if row["translation"] == "ok":
            for inputs in dispatch_inputs():
                yield (str(wave), shape, *inputs)


def digest(data):
    return sha256(data).hexdigest()


def pack(raw, status):
    """Encode exactly the measured result words, after checking each source lane."""
    with raw.open(encoding="ascii", newline="") as file:
        rows = csv.DictReader(file, delimiter="\t")
        assert tuple(rows.fieldnames) == LANE_COLUMNS
        result = []
        for prefix in expected_dispatches(status):
            wave, shape = int(prefix[0]), prefix[1]
            group = [next(rows) for _ in range(wave)]
            for lane, row in enumerate(group):
                assert tuple(row[name] for name in DISPATCH_PREFIX) == prefix
                assert row["lane"] == str(lane)
                assert row["mode_read"] == "-" and HEX_WORD.fullmatch(row["word"])
            values = [int(row["word"], 16) for row in group]
            if shape == "root-echo":
                assert all(value == (values[0] ^ lane) for lane, value in enumerate(values))
                assert values[0] == int(prefix[4], 16)
                pattern = "xor_lane"
            else:
                assert len(set(values)) == 1
                pattern = "uniform"
            result.append((*prefix, pattern, f"{values[0]:08x}", "-"))
        assert next(rows, None) is None
    return encode_tsv(COMPACT_COLUMNS, result)


def restore(compact, status):
    """Return original TSV bytes and the compact measured dispatch rows."""
    rows = table(compact)
    lanes = []
    for prefix, row in zip(expected_dispatches(status), rows, strict=True):
        assert tuple(row) == COMPACT_COLUMNS, compact
        assert tuple(row[name] for name in DISPATCH_PREFIX) == prefix
        wave, shape = int(prefix[0]), prefix[1]
        assert HEX_WORD.fullmatch(row["word"]) and row["mode_read"] == "-"
        word = int(row["word"], 16)
        if shape == "root-echo":
            assert row["pattern"] == "xor_lane" and word == int(prefix[4], 16)
            words = (f"{word ^ lane:08x}" for lane in range(wave))
        else:
            assert row["pattern"] == "uniform"
            words = (row["word"] for _ in range(wave))
        lanes.extend((*prefix, lane, value, row["mode_read"]) for lane, value in enumerate(words))
    return encode_tsv(LANE_COLUMNS, lanes), rows


def known_on_word(position, nan):
    if position == "finite":
        return "3f800000"
    if position == "last":
        return f"{int(nan, 16) | 0x00400000:08x}"
    return "40000000"


def known_off_word(position):
    return "3f800000" if position in {"first", "finite"} else "bf800000"


def mode_effect(rows):
    """Check sole-sNaN arithmetic, with bit 9 taken from the shape's actual write."""
    for row in rows:
        shape = row["shape"]
        if shape == "root-echo":
            continue
        if shape == "untouched":
            yield (None, None, row)
            continue
        if shape in {"literal-off", "literal-on"}:
            intended = int(shape == "literal-on")
        else:
            intended = int(row["ieee_bit"])
        off = known_off_word(row["position"])
        on = known_on_word(row["position"], row["nan"])
        yield (intended, on if intended else off, row)


def result_tables(before, after):
    result = []
    witnesses = []
    before_effect = list(mode_effect(before))
    after_effect = list(mode_effect(after))
    assert len(before_effect) == len(after_effect)
    for shape in CASES:
        changed_dispatches = changed_lanes = mismatches_base = mismatches_d2 = 0
        count = lanes = 0
        for (mode, predicted, old), (new_mode, new_predicted, new) in zip(before_effect, after_effect, strict=True):
            assert mode == new_mode and predicted == new_predicted
            assert tuple(old[k] for k in DISPATCH_PREFIX) == tuple(new[k] for k in DISPATCH_PREFIX)
            if old["shape"] != shape:
                continue
            count += 1
            wave = int(old["guest_wave"])
            lanes += wave
            changed_dispatches += old["word"] != new["word"]
            changed_lanes += wave * (old["word"] != new["word"])
            if mode is not None:
                # All mismatches here preserve the IEEE-off arithmetic despite a requested 1.
                if old["word"] != predicted or new["word"] != predicted:
                    assert mode == 1 and old["word"] == known_off_word(old["position"])
                mismatches_base += wave * (old["word"] != predicted)
                mismatches_d2 += wave * (new["word"] != predicted)
            if wave == 32 and old["nan"] == "7f812345" and old["sgpr_input"] in {"00000000", "00000001"}:
                witnesses.append((shape, old["position"], old["sgpr_input"], old["word"], new["word"], predicted or "n/a"))
        if count:
            result.append((shape, count, lanes, changed_dispatches, changed_lanes,
                           mismatches_base if shape != "untouched" else "n/a", mismatches_d2 if shape != "untouched" else "n/a"))
    return {
        "arithmetic.tsv": encode_tsv(("shape", "dispatches_per_run", "lane_words_per_run", "changed_dispatches", "changed_lane_words",
                                       "base_words_disagreeing_with_spec", "d2_words_disagreeing_with_spec"), result),
        "witnesses.tsv": encode_tsv(("shape", "snan_position", "sgpr_input", "base_word", "d2_word", "guest_isa_word"), witnesses),
    }


def verify(output=None, refresh_tables=False):
    provenance = table(RESULTS / "captures.tsv")
    keys = [(row["revision"], row["adapter"]) for row in provenance]
    assert keys == list(product(REVISIONS, DEVICES))
    measured = {}
    signatures = {}
    for row in provenance:
        revision, adapter = row["revision"], row["adapter"]
        directory = RESULTS / f"{revision}-{adapter}"
        assert row["source_sha"] == REVISIONS[revision]
        pci, host_wave = DEVICES[adapter]
        console = (directory / "console.txt").read_text()
        assert f"DEVICE {pci} flags=0x0 wave_min=32 wave_max={host_wave}" in console
        assert "1 passed; 0 failed" in console
        translation = directory / "translation.tsv"
        assert digest(translation.read_bytes()) == row["translation_sha256"]
        status = compile_status(translation)
        raw, dispatch = restore(RESULTS / f"{revision}-dispatches.tsv", status)
        assert digest(raw) == row["readback_sha256"]
        assert int(row["dispatches"]) == len(dispatch) == 672
        assert int(row["lanes"]) == raw.count(b"\n") - 1 == 32256
        shader_rows = table(directory / "dxil-hashes.tsv")
        supported = [(wave, shape) for (wave, shape), info in status.items() if info["translation"] == "ok"]
        assert [(int(info["guest_wave"]), info["shape"]) for info in shader_rows] == supported
        assert len(supported) == 16
        signatures[revision, adapter] = {
            (int(info["guest_wave"]), info["shape"]): info["sha256"] for info in shader_rows
        }
        for info in shader_rows:
            key = int(info["guest_wave"]), info["shape"]
            assert status[key]["details"] == info["bytes"] + " bytes"
            assert re.fullmatch(r"[0-9a-f]{64}", info["sha256"])
        assert sum(int(r["guest_wave"]) for r in dispatch if r["shape"] == "root-echo") == 4032
        if revision in measured:
            assert measured[revision] == dispatch
        measured[revision] = dispatch
        if output is not None:
            out = output / directory.name
            out.mkdir()
            (out / "readback.tsv").write_bytes(raw)
            (out / "translation.tsv").write_bytes(translation.read_bytes())
    for adapter in DEVICES:
        a, b = (signatures[revision, adapter] for revision in REVISIONS)
        assert a.keys() == b.keys()
        changed = {key for key in a if a[key] != b[key]}
        assert changed == set(product(WAVES, ("literal-on", "per-branch")))
    for name, data in result_tables(measured["base"], measured["d2"]).items():
        if refresh_tables:
            (RESULTS / name).write_bytes(data)
        else:
            assert (RESULTS / name).read_bytes() == data
        if output is not None:
            (output / name).write_bytes(data)
    print("Four original raw SHA-256 values, 104 compile statuses, 64 DXIL signatures, and 16,128 root echo words verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="restore original lane readbacks in a new directory")
    args = parser.parse_args()
    if args.output is not None:
        args.output.mkdir()
    verify(args.output)
