// SPDX-License-Identifier: GPL-3.0-or-later

// Header: reserved rows (uint32), overflow (uint32).
// Rows: site, host wave width, active lanes, lanes taking the residual branch.
void capture_wave(RWByteAddressBuffer capture, uint capacity, uint site, bool needs_residual)
{
    uint width = WaveGetLaneCount();
    uint active = WaveActiveCountBits(true);
    uint hits = WaveActiveCountBits(needs_residual);
    if (!WaveIsFirstLane())
        return;

    uint next;
    capture.InterlockedOr(0, 0, next);
    [allow_uav_condition]
    while (next < capacity) {
        uint current;
        capture.InterlockedCompareExchange(0, next, next + 1, current);
        if (current == next) {
            capture.Store4(8 + 16 * next, uint4(site, width, active, hits));
            return;
        }
        next = current;
    }
    capture.InterlockedOr(4, 1);
}
