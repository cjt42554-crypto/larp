#!/usr/bin/env python3
"""Enumerate v_mbcnt expectations from the count of bits below each lane."""

print("host_width\tguest_width\tselected\tthread\tlane\tlo\thi\tchain\tfrom_low_ballot")
for host_width, guest_width in [(32, 32), (32, 64), (64, 64)]:
    for selected in [3, 19]:
        rejected_local_ballot = 0
        for thread in range(64):
            lane = thread % guest_width
            wave_start = thread - lane
            low = sum(bit < lane for bit in range(32))
            high = sum(bit < lane for bit in range(32, 64))
            from_low_ballot = sum(
                wave_start + bit == selected and 32 + bit < lane
                for bit in range(32)
            )
            derived = [
                5 + min(lane, 32),
                7 + max(lane - 32, 0),
                lane,
                11 + (max(lane - 32, 0) > selected),
            ]
            values = [5 + low, 7 + high, low + high, 11 + from_low_ballot]
            assert values == derived
            rejected_local_ballot += from_low_ballot
            print(host_width, guest_width, selected, thread, lane, *values, sep="\t")
        assert rejected_local_ballot == (
            31 - selected if guest_width == 64 else 0
        )
