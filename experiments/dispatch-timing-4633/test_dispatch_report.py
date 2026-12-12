#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later

from io import StringIO
import unittest

from dispatch_report import COUNTERS, MARKER, compare, read_capture


PROGRAM = "0aa7934094794dbf"


def entry(index, rows="-", **totals):
    values = " ".join(f"{key}={totals.get(key, 0)}" for key in COUNTERS)
    return f"{MARKER}program={PROGRAM} window={index} {values} rows={rows}\n"


class ReportTests(unittest.TestCase):
    def test_separates_distinct_queues_and_group_counts(self):
        a = read_capture(StringIO(entry(
            1,
            "graphics,8,1,1,1000000,125,129;graphics,8,1,1,1000000,131,139;"
            "compute,8,1,1,2000000,78,80;graphics,4,1,1,1000000,222,222",
            observed=4, exported=4,
        )))
        b = read_capture(StringIO(entry(
            1,
            "graphics,8,1,1,1000000,125,135;graphics,8,1,1,1000000,140,154",
            observed=2, exported=2,
        )))
        result = compare(a, b)
        self.assertTrue(result["a"]["complete_accounting"])
        values = {(r["queue"], tuple(r["groups"])): r for r in result["shapes"]}
        graphics = values["graphics", (8, 1, 1)]
        self.assertEqual(graphics["a"]["p50_us"], 6)
        self.assertEqual(graphics["b"]["p50_us"], 12)
        self.assertAlmostEqual(graphics["a"]["p95_us"], 7.8)
        self.assertEqual(graphics["delta"]["p50_us"], {"absolute_us": 6, "percent": 100})
        self.assertEqual(values["compute", (8, 1, 1)]["a"]["p50_us"], 1)
        missing = values["graphics", (4, 1, 1)]
        self.assertEqual(missing["a"]["p50_us"], 0)
        self.assertIsNone(missing["b"]["p50_us"])
        self.assertIsNone(missing["delta"]["p50_us"]["percent"])

    def test_pending_and_losses_remain_visible_with_window_selection(self):
        base = read_capture(StringIO(
            entry(1, observed=2, allocation_lost=1, pending=1)
            + entry(2, "graphics,1,1,1,1000000,40,41",
                    observed=4, allocation_lost=1, capacity_lost=1, pending=1,
                    exported=1, repeats=2)
            + entry(3, observed=4, allocation_lost=1, capacity_lost=1,
                    abandoned=1, exported=1, repeats=2)
        ))
        compared = compare(base, base, [2, 2], [3, 3])
        self.assertEqual(compared["a"]["pending_at_start"], 1)
        self.assertEqual(compared["a"]["pending_at_end"], 1)
        self.assertEqual(compared["a"]["losses"]["capacity_lost"], 1)
        self.assertEqual(compared["a"]["losses"]["allocation_lost"], 0)
        self.assertEqual(compared["a"]["losses"]["repeats"], 2)
        self.assertFalse(compared["a"]["complete_accounting"])
        self.assertFalse(compared["b"]["complete_accounting"])
        self.assertIsNone(compared["shapes"][0]["b"]["p50_us"])

    def test_export_integrity_failure_is_rejected(self):
        for sample, error in (
            (entry(1, observed=2, invalid=1), "coverage counters"),
            (entry(1, observed=9, exported=9), "exported count"),
            (entry(1, "compute,1,1,1,900,1000,99", observed=1, exported=1), "reversed"),
            (entry(1, "compute,1,1,1,0,20,99", observed=1, exported=1), "frequency"),
            (entry(2), "reordered"),
            (entry(1) + entry(3), "reordered"),
        ):
            with self.subTest(error=error):
                with self.assertRaisesRegex(ValueError, error):
                    read_capture(StringIO(sample))

    def test_withhold_all_deltas_when_other_shapes_lose_samples(self):
        first = "graphics,8,1,1,1000000,90,95"
        a = read_capture(StringIO(entry(1, first, observed=1, exported=1)))
        for field in ("allocation_lost", "capacity_lost", "abandoned", "clock_lost",
                      "export_lost", "invalid", "repeats", "pending"):
            with self.subTest(field=field):
                count = 1 if field == "repeats" else 2
                broken = entry(1, first, observed=count, exported=1, **{field: 1})
                result = compare(a, read_capture(StringIO(broken)))
                self.assertEqual(result["comparable_shapes"], 0)
                shape = result["shapes"][0]
                self.assertEqual(shape["a"]["p50_us"], 5)
                self.assertEqual(shape["delta_withheld"], "incomplete_accounting")
                for delta in shape["delta"].values():
                    self.assertIsNone(delta["absolute_us"])
                    self.assertIsNone(delta["percent"])

    def test_pending_at_either_boundary_blocks_only_the_selected_range(self):
        row = "compute,4,1,1,9000000,90,99"
        log = read_capture(StringIO(
            entry(1, row, observed=2, exported=1, pending=1)
            + entry(2, row, observed=2, exported=2)
            + entry(3, row, observed=3, exported=3)
        ))
        for bounds in ([1, 1], [2, 2]):
            self.assertEqual(compare(log, log, bounds)["comparable_shapes"], 0)
        for bounds in ([1, 2], [3, 3], [1, 3]):
            self.assertEqual(compare(log, log, bounds)["comparable_shapes"], 1)

    def test_matched_zero_duration_retains_absolute_delta(self):
        a = read_capture(StringIO(entry(
            1, "compute,1,1,1,1000000,20,20", observed=1, exported=1,
        )))
        b = read_capture(StringIO(entry(
            1, "compute,1,1,1,1000000,20,22", observed=1, exported=1,
        )))
        delta = compare(a, b)["shapes"][0]["delta"]["p50_us"]
        self.assertEqual(delta, {"absolute_us": 2, "percent": None})

    def test_queues_keep_independent_frequencies(self):
        s = entry(1, "compute,1,1,1,20,20,22", observed=1, exported=1)
        log = read_capture(StringIO(s))
        other = read_capture(StringIO(s.replace(",20,20,", ",30,20,")))
        result = compare(log, other)
        self.assertEqual(result["shapes"][0]["delta_withheld"], "different_queue_clocks")
        self.assertEqual(result["comparable_shapes"], 0)
        with self.assertRaisesRegex(ValueError, "frequency changed"):
            read_capture(StringIO(s + entry(
                2, "compute,1,1,1,30,24,26", observed=2, exported=2,
            )))

    def test_mixed_programs_duplicate_fields_and_extra_rows(self):
        s = entry(1, "compute,1,1,1,20,20,22", observed=1, exported=1)
        log = read_capture(StringIO(s))
        other = read_capture(StringIO(s.replace(PROGRAM, "1111111111111111")))
        with self.assertRaisesRegex(ValueError, "different guest programs"):
            compare(log, other)
        with self.assertRaisesRegex(ValueError, "missing, duplicated"):
            read_capture(StringIO(s.replace("window=1", "window=1 window=1")))
        with self.assertRaisesRegex(ValueError, "window limit"):
            read_capture(StringIO(entry(
                1, ";".join(["compute,1,1,1,1,20,22"] * 16_385),
                observed=16_385, exported=16_385,
            )))

    def test_no_samples_never_yields_comparison(self):
        empty = read_capture(StringIO(entry(1)))
        self.assertFalse(compare(empty, empty)["a"]["complete_accounting"])
        self.assertEqual(compare(empty, empty)["shapes"], [])

    def test_prefix_and_colors_do_not_leak_into_results(self):
        capture = read_capture(StringIO(
            "unrelated player details\n\x1b[32mINFO\x1b[0m crate: "
            + entry(1, "graphics,1,1,1,100,20,21", observed=1, exported=1)
        ))
        self.assertEqual(capture[0], PROGRAM)
        self.assertEqual(capture[1][0].rows[0].elapsed_us(), 10_000)


if __name__ == "__main__":
    unittest.main()
