#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
import tempfile
import unittest

from report import HEADER, read_log, summarize


def complete(visits, extra=''):
    return (f'INFO larp_gpu::fp16_wave_capture: FP16 wave capture complete program=f8425d3c03df62a0 '
            f'list=8 groups=[2, 1, 1] queue=0 submission=15 visits={visits} {extra} wave_histogram={HEADER}')


class ReportTest(unittest.TestCase):
    def test_mixed_sites_and_host_widths_are_weighted_by_actual_visits(self):
        lines = [complete(4, 'storage="histogram" sites=3 hit_waves=3 active_lanes=43 hit_lanes=11'),
                 '0x20,packed-low,32,8,1,2', '0x20,packed-high,32,16,0,1', '0x24,fma,64,11,9,1']
        result = summarize(lines)
        window = result['windows'][0]
        self.assertEqual(window['report'], 'complete')
        self.assertEqual(window['wave_visits'], 4)
        self.assertEqual(window['compiled_sites'], 3)
        self.assertEqual(window['active_lane_visits'], 43)
        self.assertEqual(window['lane_hits'], 11)
        self.assertEqual(window['percent_waves_with_hits'], 75.0)
        self.assertAlmostEqual(window['percent_active_lanes_with_hits'], 100 * 11 / 43)
        self.assertEqual(len(window['sites']), 3)
        self.assertEqual(len(result['production_programs_without_an_event']), 3)

    def test_partial_or_inconsistent_windows_have_no_rates(self):
        for lines in ([complete(3), '0x20,fma,32,1,1,1'],
                      [complete(1), '0x20,fma,32,2,3,1'],
                      [complete(2), '0x20,fma,32,1,1,1', '0x20,fma,32,1,1,1'],
                      [complete(1, 'hit_waves=0'), '0x20,fma,32,1,1,1'],
                      [complete(1, 'sites=0'), '0x20,fma,32,1,1,1'],
                      [complete(1), '0x20,fma,32,1,1,1', '0x24,packed-high,3']):
            with self.subTest(lines=lines):
                window = summarize(lines)['windows'][0]
                self.assertEqual(window['report'], 'incomplete')
                self.assertNotIn('percent_waves_with_hits', window)

    def test_empty_observation_and_missing_event_are_distinct(self):
        lines = [complete(0), 'WARN larp_gpu::fp16_wave_capture: FP16 wave capture missing '
                 'program=0709e8356abd9082 list=9 status="closed-never-submitted" reason="reset"']
        empty, missing = summarize(lines)['windows']
        self.assertEqual(empty['report'], 'complete')
        self.assertEqual(empty['wave_visits'], 0)
        self.assertIsNone(empty['percent_active_lanes_with_hits'])
        self.assertEqual((missing['report'], missing['status']), ('missing', 'closed-never-submitted'))
        self.assertNotIn('sites', missing)

    def test_windows_with_same_program_stay_independent(self):
        result = summarize([complete(1), '0x20,fma,32,1,0,1', complete(1), '0x20,fma,32,1,1,1'])
        self.assertEqual([w['percent_waves_with_hits'] for w in result['windows']], [0.0, 100.0])

    def test_other_backend_wave_widths(self):
        for width in (4, 8, 16, 128):
            window = summarize([complete(1), f'0x20,fma,{width},{width},1,1'])['windows'][0]
            self.assertEqual(window['report'], 'complete')
            self.assertEqual(window['percent_active_lanes_with_hits'], 100 / width)

    def test_utf16_windows_log_and_unrelated_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'capture.log'
            path.write_text('\x1b[32m' + complete(1) + '\x1b[0m\n0x20,fma,32,1,1,1\n', encoding='utf-16')
            self.assertEqual(read_log(path)['windows'][0]['wave_visits'], 1)
        with self.assertRaisesRegex(ValueError, 'no FP16'):
            summarize(['unrelated application startup'])


if __name__ == '__main__':
    unittest.main()
