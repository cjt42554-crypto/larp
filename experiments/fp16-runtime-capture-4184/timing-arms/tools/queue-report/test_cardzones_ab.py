import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cardzones_ab as zones


SAMPLE = Path(__file__).with_name("fixtures") / "cardzones"


class CardzonesABTest(unittest.TestCase):
    def setUp(self):
        self.baseline = zones.read_windows(SAMPLE / "baseline.log")
        self.candidate = zones.read_windows(SAMPLE / "candidate.log")
        self.pairs = zones.read_pairs(SAMPLE / "pairs.tsv", self.baseline, self.candidate)
        self.comparison = zones.compare(self.baseline, self.candidate, self.pairs)

    def selected(self, queue, program):
        return next(row for row in self.comparison["zones"]
                    if (row["queue"], row["program"]) == (queue, zones.PROGRAMS[program]))

    def test_weights_use_only_the_common_pairs_and_each_runs_own_denominator(self):
        target = self.selected("graphics", 0)
        frames, stretches = (target["paired"][metric] for metric in ("ms_per_frame", "ms_per_stretch"))
        self.assertEqual(frames["covered_pairs"], 2)
        self.assertAlmostEqual(frames["baseline"], 8 / 30)
        self.assertAlmostEqual(frames["candidate"], 10 / 30)
        self.assertEqual(frames["percent"], 25)
        self.assertEqual(stretches["covered_pairs"], 3)
        self.assertEqual(stretches["baseline"], 9 / 9)
        self.assertAlmostEqual(stretches["candidate"], 12 / 7)
        self.assertAlmostEqual(target["candidate"]["ms_per_frame"], 12 / 35)
        self.assertEqual(target["baseline"]["longest_stretch_ms"], 4)
        self.assertEqual(target["candidate"]["longest_stretch_ms"], 4)

    def test_missing_and_clockless_windows_reduce_coverage(self):
        target = self.selected("graphics", 0)
        self.assertEqual(target["observed_pairs"], 3)
        self.assertEqual(target["baseline"]["observed_frames"], 30)
        self.assertEqual(target["baseline"]["frames"], 60)
        self.assertEqual(target["candidate"]["observed_windows"], 4)
        self.assertEqual(target["candidate"]["clocked_windows"], 3)
        self.assertEqual(target["candidate"]["observed_stretches"], 9)
        self.assertEqual(target["candidate"]["clocked_stretches"], 7)
        self.assertIsNone(target["by_pair"][2]["ms_per_stretch"]["delta"])
        self.assertIsNone(target["by_pair"][3]["ms_per_frame"]["delta"])
        self.assertEqual(target["by_pair"][3]["ms_per_stretch"]["covered_pairs"], 1)

    def test_known_zero_has_an_observation_and_undefined_percent(self):
        target = self.selected("graphics", 1)
        self.assertEqual(target["baseline"]["observed_windows"], 1)
        self.assertEqual(target["baseline"]["ms_per_stretch"], 0)
        self.assertEqual(target["paired"]["ms_per_stretch"]["delta"], 2)
        self.assertIsNone(target["paired"]["ms_per_stretch"]["percent"])
        missing = self.selected("graphics", 3)
        self.assertEqual(missing["baseline"]["observed_windows"], 0)
        self.assertIsNone(missing["baseline"]["observed_stretches"])
        self.assertIsNone(missing["baseline"]["ms_per_stretch"])

    def test_queues_and_global_mark_losses_are_preserved(self):
        target = self.selected("compute", 2)
        self.assertEqual(target["baseline"]["observed_stretches"], 1)
        self.assertEqual(target["baseline"]["clocked_windows"], 0)
        self.assertEqual(self.comparison["baseline_counts"]["marks_not_taken"], 9)
        self.assertEqual(self.comparison["baseline_counts"]["windows_with_untaken_marks"], 2)
        self.assertEqual(self.comparison["pairs"][2]["candidate_marks_not_taken"], 1)

    def test_wrapped_utf16_log_matches_plain_utf8_log(self):
        plain = (SAMPLE / "baseline.log").read_text(encoding="utf-8").splitlines()
        wrapped = [line[i:i + 79] for line in plain for i in range(0, len(line), 79)]
        with TemporaryDirectory() as directory:
            file = Path(directory) / "wrapped.log"
            file.write_text("\n".join(wrapped) + "\n", encoding="utf-16")
            self.assertEqual(zones.read_windows(file), self.baseline)

    def test_malformed_window_is_rejected(self):
        record = list(self.baseline.values())[0]
        record["queues"]["graphics"]["zones"][zones.PROGRAMS[0]]["ticks"] = 1
        with self.assertRaisesRegex(ValueError, "longest stretch"):
            zones.check_window(record)

    def test_manifest_requires_unique_explicit_windows(self):
        source = (SAMPLE / "pairs.tsv").read_text(encoding="utf-8")
        last = source.splitlines()[-1]
        with TemporaryDirectory() as directory:
            file = Path(directory) / "pairs.tsv"
            file.write_text(source + last + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "used once"):
                zones.read_pairs(file, self.baseline, self.candidate)
            file.write_text(source.replace("00:01:04Z", "00:01:09Z"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "absent"):
                zones.read_pairs(file, self.baseline, self.candidate)

    def test_timestamp_integrity_and_legacy_only_log(self):
        self.assertEqual(zones.window_id("2026-01-01T01:00:01+01:00"), "2026-01-01T00:00:01.000000Z")
        with self.assertRaises(ValueError):
            zones.window_id("2026-01-01T00:00:01")
        with TemporaryDirectory() as directory:
            file = Path(directory) / "old.log"
            file.write_text("2026-01-01T00:00:01Z the card's time by what ran\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "no selected compute-zone reports"):
                zones.read_windows(file)
        json.dumps(self.comparison, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
