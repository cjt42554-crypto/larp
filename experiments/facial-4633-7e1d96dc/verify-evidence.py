#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the preserved readbacks, conversion controls, timings and loader routes."""

from collections import Counter, defaultdict
import csv
from itertools import product
import json
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parent
EVIDENCE = ROOT / "evidence"


def module(name, path):
    spec = spec_from_file_location(name, path)
    loaded = module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


def rows(path):
    with path.open(newline="") as stream:
        reader = csv.reader(stream, delimiter="\t")
        next(reader)
        return list(reader)


def verify_submissions(canonical):
    matrix = rows(EVIDENCE / 'compile-matrix.tsv')
    assert len(matrix) == len({r[0] for r in matrix}) == 32
    programs = {r[0]: r for r in matrix}
    assert Counter((r[1], r[4]) for r in matrix) == {
        ('refused', 'supported'): 8, ('supported', 'supported'): 10, ('refused', 'refused'): 14}
    assert all('-wave64-masked-' in r[0] for r in matrix if r[1] != r[4])
    expected = set(product(('base', 'head'), ('nvidia', 'radeon'), ('full', 'masked'), ('mixed', 'pairs')))
    expected -= {('base', 'radeon', 'masked', p) for p in ('mixed', 'pairs')}
    for role, adapter, mode, pattern, pci, wave, _, digest, readback in rows(EVIDENCE / 'physical-shaders.tsv'):
        expected.remove((role, adapter, mode, pattern))
        assert (pci, wave) == {'radeon': ('1002:13c0', '64'), 'nvidia': ('10de:2d59', '32')}[adapter]
        program = programs[f'{pattern}-wave{wave}-{mode}-group64-final']
        assert digest != '-' and digest == program[3 if role == 'base' else 6]
        assert readback == canonical[mode]
    assert not expected

    manifest = json.loads((EVIDENCE / 'single-shader-manifest.json').read_text())
    arms = manifest['formula_on_only_sha256']
    shared = manifest['shared_sha256']
    shader = '0aa7934094794dbf.compute.dxil'
    assert set(arms) == {shader, 'heap-2097152/' + shader}
    assert len(shared) == 6 and not arms.keys() & shared.keys()
    remaining = {name: value for name, value in (arms | shared).items() if name.endswith('.dxil')}
    for line in (EVIDENCE / 'loader-dxil-manifest.tsv').read_text().splitlines():
        heap, program, size, digest = line.split()
        prefix = {'1000000': '', '2097152': 'heap-2097152/'}[heap]
        assert int(size) > 0 and remaining.pop(prefix + program + '.compute.dxil') == digest
    assert not remaining
    roles = set(product(('radeon', 'nvidia'), ('control', 'head')))
    hashes = {}
    for adapter, role, _, digest, _, status in rows(EVIDENCE / 'formula-psos.tsv'):
        roles.remove((adapter, role))
        assert status == 'pass' and hashes.setdefault(role, digest) == digest
    assert not roles and hashes['control'] != hashes['head'] == arms[shader]


def verify_witnesses(formula):
    failures = defaultdict(Counter)
    seen = set()
    for adapter, case, number, buf, count, index, want, got in rows(EVIDENCE / 'hazard-failure-witnesses.tsv'):
        key = (adapter, case, number, buf)
        assert key not in seen and 0 <= int(number) < 12 and int(count) > 0 and want != got
        seen.add(key)
        failures[adapter, case][int(number)] += int(count)
    assert len(failures) == 4
    checked = set()
    for row in rows(EVIDENCE / 'readback-summary.tsv'):
        adapter, kind, case, role, rounding = row[:5]
        key = (adapter, kind, case, role)
        assert key not in checked and role in ('head', 'prior')
        checked.add(key)
        assert adapter in formula.ADAPTERS and kind in ('reverse', 'forward', 'values', 'hazard')
        assert case in (formula.HAZARDS if kind == 'hazard' else formula.TIMED)
        assert rounding == formula.identify(EVIDENCE / f'{adapter}-conversion.tsv')
        count = 12 if kind == 'hazard' else 1
        assert int(row[9]) == count and (int(row[7]) > 0) == (kind == 'hazard')
        by_dispatch = failures[adapter, case] if role == 'prior' and kind == 'hazard' else Counter()
        totals = [by_dispatch[i] for i in range(count)]
        assert list(map(int, row[10:])) == [len(by_dispatch), min(totals), max(totals), sum(totals)]
    assert len(checked) == 56


def main():
    reduction = module("reduction_check", ROOT / "reduction" / "verify-results.py")
    canonical = {}
    for mode, expected in (
        ("full", (12, 768, 0, 5, 1, 6, 0, 3)),
        ("masked", (288, 5820, 12612, 144, 92, 40, 12, 62)),
    ):
        readback = EVIDENCE / f"{mode}-readback.tsv"
        assert reduction.verify(readback) == expected
        canonical[mode] = sha256(readback.read_bytes()).hexdigest()
    verify_submissions(canonical)

    sys.path.insert(0, str(ROOT / "formula"))
    try:
        formula = module("formula_check", ROOT / "formula" / "verify.py")
        verify_witnesses(formula)
        conversions, timing = [], []
        for adapter in formula.ADAPTERS:
            mode = formula.identify(EVIDENCE / f"{adapter}-conversion.tsv")
            conversions.append([adapter, mode])
            for order in ("forward", "reverse"):
                raw = EVIDENCE / f"{adapter}-{order}-timestamps.tsv"
                timing.extend([str(item) for item in row] for row in formula.latency(raw, adapter, order))
        assert conversions == rows(EVIDENCE / "conversion-modes.tsv")
        assert timing == rows(EVIDENCE / "timing-summary.tsv")
    finally:
        sys.path.pop(0)
    loader = module("loader_check", ROOT / "loader" / "verify.py")
    loader.verify(EVIDENCE / "loader-routing.tsv")
    print("Verified both canonical lane readbacks, both rounding controls and all 2,048 timestamp pairs.")


if __name__ == "__main__":
    main()
