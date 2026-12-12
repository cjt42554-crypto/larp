"""In-memory examples for the verifier. These are synthetic unit-test inputs."""

import csv
import io
import unittest

from analyze import (
    BATCH, CELLS, HEADER, INTERACTION, PERIOD_FLOOR_NS, PINS, PLATFORMS, POSITION, RATE,
    REFILL, ROUNDS, SHAPES, TARGETS, blocks, contrasts, coverage, design, load, scheduled_order,
)


def fake_capture():
    rows = []
    for platform in PLATFORMS:
        for kind, voices in CELLS:
            ring, ticks = SHAPES[voices]
            demand = ticks * voices * BATCH
            wall = ticks * BATCH * 64 * 10**9 // RATE + 100_000
            for number in ROUNDS:
                order = scheduled_order(platform, kind, voices, number)
                for position in POSITION:
                    variant = order[position - 1]
                    scale = dict(zip(PINS, (100, 80, 70, 49)))[variant]
                    cpu = scale * 1_000_000
                    row = dict(
                        platform=platform, kind=kind, voices=voices, round=number, order=order, position=position,
                        variant=variant, arm="head" if variant in "BD" else "base", commit=PINS[variant],
                        target=TARGETS[platform], scenario="balanced", workers=1 + (variant in "BD"), contexts=2 * voices,
                        ring=ring, batch=BATCH, ticks=ticks, nominal_period_ns=PERIOD_FLOOR_NS,
                        period_overridden="false", latency_hooks="false", rate_hz=RATE, channels=2,
                        audio_lock="false", requested_win_priority=1,
                        wall_ns=wall, process_cpu_ns=cpu, process_cpu_pct=f"{100 * cpu / wall:.6f}",
                        rss_before_bytes=4_000_000, rss_after_bytes=4_000_000 + scale,
                        lifetime_peak_rss_before_bytes=4_000_000, lifetime_peak_rss_after_bytes=5_000_000,
                        preflight_pcm_bytes_per_voice=256 * min(ring, 8), demand=demand, delivered=demand, missing=0,
                        slot_underruns=0, underrun_ticks=0, dispatch_late_p50_ns=10_000, dispatch_late_p95_ns=20_000,
                        dispatch_late_max_ns=100_000, dispatch_late_at_least_period=0,
                    )
                    if kind == "plain":
                        row.update(dict.fromkeys(REFILL, "NA"))
                    else:
                        row.update(
                            active="true", raw="false", prefill_per_slot=ring, accepted_requests=voices * ticks,
                            partial_requests=0, paired_requests=voices * ticks, unpaired_requests=0, accepted_blocks=demand,
                            paired_blocks=demand, unpaired_blocks=0, first_p50_ns=scale * 1_000, first_p95_ns=scale * 2_000,
                            last_p50_ns=scale * 3_000, last_p95_ns=scale * 4_000, tail_published_blocks=voices * BATCH,
                            first_in_tail=voices, last_in_tail=voices, tail_last_publish_ns=30_000,
                        )
                    rows.append(row)
    return rows


def parse(rows, fields=HEADER):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields, delimiter="\t", lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    stream.seek(0)
    return load(stream)


class FactorTest(unittest.TestCase):
    def get_refill(self, rows):
        return next(row for row in rows if row["kind"] == "refill")

    def test_rotation_starts_at_the_documented_positions(self):
        first_round = ["ABDC", "BCAD", "CDBA", "DACB", "CDBA", "DACB", "ABDC", "BCAD"]
        twelfth_round = ["DACB", "ABDC", "BCAD", "CDBA", "BCAD", "CDBA", "DACB", "ABDC"]
        for number, expected in ((1, first_round), (12, twelfth_round)):
            self.assertEqual([scheduled_order(platform, kind, voices, number)
                              for platform in PLATFORMS for kind, voices in CELLS], expected)

    def test_full_schedule_and_effect_math(self):
        grouped = parse(fake_capture())
        plan = list(design(grouped))
        self.assertEqual(len(plan), 32)
        self.assertTrue(all(row[f"position_{index}"] == 3 for row in plan for index in POSITION))
        observations = list(blocks(grouped))
        self.assertEqual(len(observations), 2592)
        summary = list(contrasts(observations))
        self.assertEqual(len(summary), 720)
        cpu = [r for r in summary if r["platform"] == "linux" and r["voices"] == 16 and r["metric"] == "process_cpu_ns"]
        keyed = {(r["effect"], r["stratum"]): r for r in cpu}
        worker = keyed["workers_at_stock_decoder", "ALL"]
        self.assertEqual((worker["delta_median"], worker["lower"], worker["blocks"]), (-20_000_000, 12, 12))
        self.assertAlmostEqual(worker["paired_pct_median"], -20)
        self.assertEqual(keyed["workers_at_stock_decoder", "candidate_first"]["lower"], 6)
        self.assertEqual(keyed["workers_at_stock_decoder", "candidate_second"]["lower"], 6)
        interaction = keyed[INTERACTION, "ALL"]
        self.assertEqual(interaction["delta_median"], -1_000_000)
        self.assertAlmostEqual(interaction["positive_ratio_geomean"], 0.875)
        self.assertEqual(interaction["ratio_below_one"], 12)
        self.assertTrue(all(r["kind"] == "plain" for r in summary if r["metric"] == "process_cpu_ns"))
        self.assertTrue(all(r["kind"] == "refill" for r in summary if r["metric"] in ("first_p50_ns", "last_p95_ns")))
        wine_d = next(r for r in coverage(grouped) if r["platform"] == "wine" and r["kind"] == "plain" and r["variant"] == "D")
        self.assertEqual(wine_d["wine_plain_cpu_off_10ms_grid"], 12)

    def test_missing_and_duplicate_rows(self):
        rows = fake_capture()
        with self.assertRaisesRegex(ValueError, r"missing [ABCD]: wine refill 16 voices round 12"):
            parse(rows[:-1])
        with self.assertRaisesRegex(ValueError, "duplicate variant"):
            parse(rows + rows[:1])

    def test_wrong_order_and_wrong_position(self):
        rows = fake_capture()
        rows[0]["order"] = "BCAD"
        with self.assertRaisesRegex(ValueError, "expected order"):
            parse(rows)
        rows = fake_capture()
        rows[0]["position"] = 2
        with self.assertRaisesRegex(ValueError, "requires variant"):
            parse(rows)

    def test_mismatched_commit_and_layout(self):
        rows = fake_capture()
        rows[0]["commit"] = PINS["B"]
        with self.assertRaisesRegex(ValueError, "source pin mismatch"):
            parse(rows)
        rows = fake_capture()
        rows[0]["contexts"] -= 1
        with self.assertRaisesRegex(ValueError, "worker or context count"):
            parse(rows)

    def test_bad_pairing_and_tail(self):
        rows = fake_capture()
        self.get_refill(rows)["paired_requests"] -= 1
        with self.assertRaisesRegex(ValueError, "unpaired"):
            parse(rows)
        rows = fake_capture()
        self.get_refill(rows)["tail_published_blocks"] += 1
        with self.assertRaisesRegex(ValueError, "tail pairing"):
            parse(rows)

    def test_partial_shortage_without_unpaired_work(self):
        rows = fake_capture()
        row = self.get_refill(rows)
        row.update(partial_requests=1, missing=3, slot_underruns=1, underrun_ticks=1)
        for key in ("delivered", "accepted_blocks", "paired_blocks"):
            row[key] -= 3
        runs = [r for r in coverage(parse(rows)) if r["kind"] == "refill" and r["runs_with_missing"]]
        self.assertEqual([r["missing"] for r in runs], [3])

    def test_strict_schema_and_runtime_mode(self):
        rows = fake_capture()
        with self.assertRaisesRegex(ValueError, "factor TSV schema"):
            parse(rows, HEADER[:-1])
        rows[0]["paired_requests"] = 1
        with self.assertRaisesRegex(ValueError, "plain run carries refill"):
            parse(rows)
        rows = fake_capture()
        rows[0]["audio_lock"] = "true"
        with self.assertRaisesRegex(ValueError, "audio_lock changes within"):
            parse(rows)

    def test_zero_cpu_handling(self):
        rows = fake_capture()
        a = next(r for r in rows if r["variant"] == "A" and r["kind"] == "plain")
        a.update(process_cpu_ns=0, process_cpu_pct="0.000000")
        grouped = parse(rows)
        selected = [r for r in contrasts(list(blocks(grouped))) if r["platform"] == a["platform"] and r["voices"] == a["voices"]
                    and r["metric"] == "process_cpu_ns" and r["stratum"] == "ALL"]
        keyed = {r["effect"]: r for r in selected}
        for name in ("workers_at_stock_decoder", INTERACTION):
            self.assertEqual(keyed[name]["blocks_with_delta"], 12)
            self.assertEqual(keyed[name]["ratio_blocks"], 11)


if __name__ == "__main__":
    unittest.main()
