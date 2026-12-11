#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify guarded translation identity and count actual DXIL and readback results."""

from argparse import ArgumentParser
from collections import Counter
import csv
from hashlib import sha256
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent
ROLES = ("head", "corrected")
ADAPTERS = {"radeon": "1002:13c0", "nvidia": "10de:2d59"}
ENVIRONMENTS = ("unset", "on")
PROGRAMS = ("packed", "mode-rtz", "mode-rne")


def combinations():
    for role in ROLES:
        for driver in ADAPTERS:
            for env in ENVIRONMENTS:
                yield role, driver, env


def signatures(phase):
    data = {}
    for role, driver, env in combinations():
        directory = ROOT / phase / role / driver / env
        for program in PROGRAMS:
            stem = directory / program
            instructions = stem.with_suffix(".dxil.txt").read_text()
            main = re.search(r"(?ms)^define [^\n]+\{\n(.*?)^\}", instructions).group(1)
            body = [line.split(";", 1)[0].strip() for line in main.splitlines()]
            count = sum(bool(line and not line.endswith(":")) for line in body)
            pack = len(re.findall(r"call .*@dx\.op\.legacyF32ToF16\(", main))
            widen = len(re.findall(r"call .*@dx\.op\.legacyF16ToF32\(", main))
            assert "Validation succeeded" in stem.with_suffix(".dxv.log").read_text()
            raw = stem.with_suffix(".dxil").read_bytes()
            data[role, driver, env, program] = len(raw), count, pack, widen, sha256(raw).hexdigest()
    return data


def verify_dxil():
    data = signatures("emit")
    print("role\tdriver\tenv\tprogram\tbytes\tdxil_instructions\tlegacy_narrow\tlegacy_widen\tsha256")
    for key, value in data.items():
        print(*key, *value, sep="\t")
        role, driver, env, program = key
        guarded = (driver, env) == ("nvidia", "on") and program != "mode-rne"
        wanted_conversions = (2 if program == "packed" else 1) if guarded else 0
        assert value[2] == wanted_conversions, key
        assert value[3] == (wanted_conversions if role == "corrected" else 0), key
        if not guarded:
            assert value == data["head", driver, "unset", program], key
    return data


def verify_gpu(data):
    assert signatures("readback") == data, "A physical replay used different DXIL"
    print("\nrole\tdriver\tenv\tprogram\tsamples\trtz_misses\trne_misses")
    for role, driver, env in combinations():
        directory = ROOT / "readback" / role / driver / env
        active = driver == "nvidia" and env == "on"
        assert (f"adapter={ADAPTERS[driver]} flags=0x0 host_nvidia={'true' if driver == 'nvidia' else 'false'} "
                f"env={'1' if env == 'on' else 'unset'} active={'true' if active else 'false'}") in (
                    directory / "readback.log").read_text()
        with (directory / "readback.tsv").open(newline="") as stream:
            rows = list(csv.DictReader(stream, delimiter="\t"))
        ids = {(row["path"], row["class"], row["input"]) for row in rows}
        assert len(ids) == len(rows) == 804
        samples = Counter(row["path"] for row in rows)
        rtz = Counter(row["path"] for row in rows if row["result"] != row["rtz"])
        rne = Counter(row["path"] for row in rows if row["result"] != row["rne"])
        for program in PROGRAMS:
            assert samples[program] == 268
            print(role, driver, env, program, samples[program], rtz[program], rne[program], sep="\t")
            if program == "mode-rne":
                assert rne[program] == 0
            elif role == "head" and active:
                assert rtz[program] > 0
            else:
                assert rtz[program] == 0


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--physical", action="store_true")
    options = parser.parse_args()
    dxil = verify_dxil()
    if options.physical:
        verify_gpu(dxil)
