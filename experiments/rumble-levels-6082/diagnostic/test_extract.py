"""Exercise the log reader using only synthetic lines."""
import unittest
from extract import samples


BASE = 'TRACE larp_hle::rumble_probe: rumble sample channel="queue" low=0 high=65535'
NATIVE = BASE.replace("queue", "native_usb") + " flag0_vibration=3 motor_left=0 motor_right=255"


class Extract(unittest.TestCase):
    def test_fields_only_with_color_and_prefix(self):
        line = "unrelated prefix " + BASE.replace("low", "\x1b[1mlow\x1b[0m")
        self.assertEqual(list(samples([line])), ["queue\t1\t0\t65535\t-\t-\t-\t-"])

    def test_native_with_and_without_flag2(self):
        flags = NATIVE.replace("motor_left", "flag2_vibration=4 motor_left")
        self.assertEqual(list(samples([NATIVE, flags])), [
            "native_usb\t1\t0\t65535\t3\t-\t0\t255",
            "native_usb\t2\t0\t65535\t3\t4\t0\t255",
        ])

    def test_rejects_other_lines_and_out_of_range_values(self):
        bad = [BASE + " other=x", BASE.replace("queue", "another"),
               BASE.replace("65535", "65536"), NATIVE.replace("255", "256"),
               NATIVE.replace("native_usb", "queue"), BASE.replace("queue", "native_usb"),
               BASE.replace("larp_hle", "other")]
        self.assertEqual(list(samples(bad + [BASE])), list(samples([BASE])))
        self.assertEqual(len(list(samples(bad + [BASE]))), 1)

    def test_cap_is_per_channel(self):
        rows = list(samples([BASE] * 20 + [NATIVE] * 20))
        self.assertEqual(len(rows), 32)
        self.assertTrue(rows[16].startswith("native_usb\t1\t"))


if __name__ == "__main__":
    unittest.main()
