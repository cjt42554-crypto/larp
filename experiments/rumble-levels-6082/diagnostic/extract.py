"""Emit only the numeric fields of recognized rumble samples, in capture order."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys


ANSI = re.compile(r"\x1b\[[0-9;]*m")
EVENT = re.compile(
    r'\blarp_hle::rumble_probe: rumble sample channel="(queue|sdl|native_usb|native_bluetooth)"'
    r' low=([0-9]{1,5}) high=([0-9]{1,5})'
    r'(?: flag0_vibration=([0-3])(?: flag2_vibration=([04]))?'
    r' motor_left=([0-9]{1,3}) motor_right=([0-9]{1,3}))?$'
)
HEADER = "channel\tchange\tlow\thigh\tflag0_vibration\tflag2_vibration\tmotor_left\tmotor_right"


def samples(lines):
    counts = Counter()
    for line in lines:
        if "rumble_probe" not in line:
            continue
        match = EVENT.search(ANSI.sub("", line.rstrip()))
        if not match:
            continue
        channel, low, high, flag0, flag2, left, right = match.groups()
        if channel.startswith("native_") != (flag0 is not None):
            continue
        if max(int(low), int(high)) > 65535:
            continue
        if left is not None and max(int(left), int(right)) > 255:
            continue
        if counts[channel] >= 16:
            continue
        counts[channel] += 1
        yield "\t".join([channel, str(counts[channel]), low, high,
                         flag0 or "-", flag2 or "-", left or "-", right or "-"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path, help="one plain-text log from a probe build")
    args = parser.parse_args()
    with args.log.open(encoding="utf-8", errors="replace") as stream:
        rows = list(samples(stream))
    if not rows:
        print("No matching motor samples. Check the diagnostics build and trace filter.", file=sys.stderr)
        return 1
    print(HEADER)
    print("\n".join(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
