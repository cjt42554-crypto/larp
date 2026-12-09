#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Audit synthetic GPU records and test the offline parser."""

import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from math import isclose
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

from summarize import iter_waves, read_windows, summarize_frames, summarize_waves, Wave


def half(word):
    sign = -1 if word & 0x8000 else 1
    exponent, mantissa = (word >> 10) & 31, word & 0x3ff
    assert exponent < 31
    if exponent:
        return sign * (mantissa + 1024) * Fraction(2) ** (exponent - 25)
    return sign * mantissa * Fraction(2) ** -24


def check_witnesses():
    midpoint = (half(0x3e01) + half(0x3e02)) / 2
    exact_rne = half(0x3e00) * half(0x3c01) + half(0x8001)
    exact_rtz = half(0x8400) * half(0x0400) + half(0x3c00)
    miss = half(0x3c01) ** 2

    def round_f32(value):
        return Fraction(struct.unpack("<f", struct.pack("<f", float(value)))[0])

    # These handpicked exact rationals all fit in binary64 before the f32 conversion.
    assert exact_rne < midpoint == round_f32(exact_rne)
    assert exact_rtz < 1 == round_f32(exact_rtz)
    assert all(half(word) != round_f32(miss) for word in range(0x3c00, 0x3c07))
    assert all((half(word) + half(word + 1)) / 2 != round_f32(miss) for word in range(0x3c00, 0x3c07))


def expected(width, profile, groups):
    # Count physically active lanes per site. The fixture does not depend on
    # which SV_GroupIndex happens to map to any elected cohort leader.
    if profile == 6:
        return Counter()
    if profile == 3:
        active = len(range(2, width, 7))
        hits = len(range(2, width, 14)), len(range(9, width, 14))
    elif profile == 4:
        active = width // 2
        hits = 1, active
    else:
        active = width
        hits = int(profile in (1, 5)), width if profile == 2 else 0
    if profile == 5:
        groups = (groups + 1) // 2
    waves = groups * (64 // width)
    return Counter({Wave(str(site), width, active, count): waves for site, count in enumerate(hits)})


def audit_capture(path):
    windows = read_windows(path / "windows.tsv")
    actual_counts = defaultdict(Counter)
    for key, wave in iter_waves(path / "records.tsv", windows):
        actual_counts[key][wave] += 1
    widths = {int(row["expected_width"]) for row in windows.values()}
    assert len(widths) == 1
    width, = widths
    assert width in (32, 64)
    matrix = set()
    verified = 0
    for key, window in windows.items():
        profile = int(window["profile"])
        groups = int(window["groups"])
        scale = int(window["scale_log2"])
        mode = window["rounding"]
        reference = expected(width, profile, groups)
        actual = actual_counts[key]
        assert set(actual).issubset(reference), (key, actual, reference)
        expected_rows = reference.total()
        assert window["overflow"] == int(expected_rows > window["capacity"]), key
        assert actual.total() == min(window["capacity"], expected_rows), key
        assert all(n <= reference[row] for row, n in actual.items()), key
        if not window["overflow"]:
            assert actual == reference, key
            verified += expected_rows
        matrix.add((profile, mode, scale, groups, window["capacity"]))

    sequences = {(profile, mode, scale, 4, 32) for profile in range(7)
                 for mode in ("rne", "rtz") for scale in (0, 1, 2, -1)}
    full = 128 * (64 // width) * 2
    sequences |= {(1, "rne", 0, 4, 3), (2, "rne", 0, 128, full), (2, "rne", 0, 128, full - 1)}
    assert matrix == sequences and len(windows) == len(matrix) == 59
    output = summarize_waves(path / "windows.tsv", path / "records.tsv", omit_overflow=True)
    assert output["captured_windows"] == 59 and output["empty_windows"] == 8
    assert output["complete_windows"] == 57 and output["omitted_overflow_windows"] == ["56", "58"]
    assert sum(site["wave_visits"] for site in output["sites"]) == verified
    print(f"{path.name}: wave{width}, 59 windows, {verified} verified complete wave/site visits, 2 expected overflows")


def reject(run, message):
    try:
        run()
    except ValueError as error:
        assert message in str(error), error
    else:
        raise AssertionError(f"accepted invalid fixture: {message}")


def test_frame_and_wave_inputs():
    with TemporaryDirectory() as scratch:
        path = Path(scratch)
        header = "ProcessID,SwapChainAddress,MsBetweenPresents,FrameTime,MsBetweenAppStart\n"
        for name, intervals in {"1A": (10, 15, 20), "1B": (10, 20, 25),
                                "2B": (10, 12, 13), "2A": (11, 14, 15)}.items():
            rows = "".join(f"4,0x88,{value},{value},{value}\n" for value in (0, *intervals))
            (path / f"{name}.csv").write_text(header + rows)
        manifest = path / "manifest.tsv"
        manifest.write_text("pair\tvariant\tcsv\n1\tA\t1A.csv\n1\tB\t1B.csv\n2\tB\t2B.csv\n2\tA\t2A.csv\n")
        for metric in ("MsBetweenAppStart", "FrameTime", "MsBetweenPresents"):
            values = summarize_frames(manifest, metric)
            assert values["pair_order_counts"] == {"AB": 1, "BA": 1}
            first, second = values["pairs"]
            assert first["runs"]["A"] == {"frames": 3, "mean_ms": 15.0, "p50_ms": 15, "p95_ms": 20, "p99_ms": 20}
            assert first["delta_ms"]["p99_ms"] == 5 and second["delta_ms"]["p99_ms"] == -2
            assert isclose(values["median_paired_delta_ms"]["p99_ms"], 1.5)
        (path / "2A.csv").write_text(header + "4,0x88,0,0,0\n4,0x99,10,10,10\n")
        reject(lambda: summarize_frames(manifest, "MsBetweenPresents"), "select one SwapChainAddress")
        with manifest.open("a") as fh:
            fh.write("3\tA\t1A.csv\n")
        reject(lambda: summarize_frames(manifest, "MsBetweenPresents"), "two consecutive captures")

        windows = path / "windows.tsv"
        records = path / "records.tsv"
        windows.write_text("window\tcapacity\trows\toverflow\nusable\t2\t2\t0\n")
        wave_header = "window\tsite\twave_width\tactive_lanes\tboundary_lanes\n"
        records.write_text(wave_header + "usable\ta\t32\t32\t1\nusable\ta\t32\t16\t0\n")
        site, = summarize_waves(windows, records)["sites"]
        assert site["fraction_of_visits_with_hits"] == 1 / 2 and site["fraction_of_active_lanes_at_boundary"] == 1 / 48
        assert site["visits_by_boundary_lane_count"] == {0: 1, 1: 1}
        with windows.open("a") as fh:
            fh.write("partial\t1\t1\t1\n")
        with records.open("a") as fh:
            fh.write("partial\ta\t32\t32\t32\n")
        reject(lambda: summarize_waves(windows, records), "capture saturated")
        assert summarize_waves(windows, records, omit_overflow=True)["sites"] == [site]
        records.write_text(wave_header + "usable\ta\t32\t2\t3\n")
        reject(lambda: summarize_waves(windows, records, omit_overflow=True), "invalid width or lane counts")
        records.write_text(wave_header + "usable\ta\t32\t2\t1\npartial\ta\t32\t32\t32\n")
        reject(lambda: summarize_waves(windows, records, omit_overflow=True), "row count differs from header")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, nargs="*")
    args = parser.parse_args()
    check_witnesses()
    test_frame_and_wave_inputs()
    print("Independent half witnesses and synthetic frame/wave parser checks passed.")
    for path in args.capture:
        audit_capture(path)


if __name__ == "__main__":
    main()
