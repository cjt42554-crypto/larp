// SPDX-License-Identifier: GPL-3.0-or-later

#include "capture_wave.hlsli"

cbuffer Input : register(b0)
{
    uint profile;
    uint towards_zero;
    int exponent_shift;
    uint capacity;
    uint hit_ab;
    uint hit_c;
    uint miss_ab;
    uint miss_c;
};

RWByteAddressBuffer capture : register(u0);

bool on_boundary(uint ab, uint c)
{
    float a16 = f16tof32(ab & 0xffff);
    float b16 = f16tof32(ab >> 16);
    float c16 = f16tof32(c);
    precise float product = a16 * b16;
    precise float sum = product + c16;
    uint bits = asuint(sum);
    uint magnitude = bits & 0x7fffffff;
    int bias = exponent_shift * 0x800000;
    uint first = (towards_zero ? 0x33800000 : 0x33000000) - bias;
    uint last = (towards_zero ? 0x477fe000 : 0x477ff000) - bias;
    uint minimum_normal = 0x38800000 - bias;
    uint tail = (!towards_zero && magnitude >= minimum_normal) ? 0x1000 : 0;
    return magnitude - first <= last - first && (bits & 0x1fff) == tail;
}

[WaveSize(PROBE_WAVE)]
[numthreads(64, 1, 1)]
void main(uint3 group : SV_GroupID)
{
    uint lane = WaveGetLaneIndex();
    uint width = WaveGetLaneCount();
    bool enabled = profile != 6;
    enabled &= profile != 3 || lane % 7 == 2;
    enabled &= profile != 4 || lane >= width / 2;
    enabled &= profile != 5 || (group.x & 1) == 0;

    [branch] if (enabled) {
        // Two distinct sites, like the two independent calls for packed FMA.
        bool low_hit = ((profile == 1 || profile == 5) && lane == 0)
            || (profile == 3 && lane % 14 == 2)
            || (profile == 4 && lane == width / 2);
        bool high_hit = profile == 2 || profile == 4 || (profile == 3 && lane % 14 == 9);
        bool low = on_boundary(low_hit ? hit_ab : miss_ab, low_hit ? hit_c : miss_c);
        bool high = on_boundary(high_hit ? hit_ab : miss_ab, high_hit ? hit_c : miss_c);
        capture_wave(capture, capacity, 0, low);
        capture_wave(capture, capacity, 1, high);
    }
}
