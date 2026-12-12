// SPDX-License-Identifier: GPL-3.0-or-later
cbuffer Inputs : register(b0) { uint4 data[2]; }

[numthreads(1, 1, 1)]
void main()
{
    RWBuffer<uint> output = ResourceDescriptorHeap[6];
    [unroll] for (uint i = 0; i < 2; ++i) {
        uint4 encoded = f32tof16(asfloat(data[i]));
        output[8 + 4 * i] = encoded.x;
        output[9 + 4 * i] = encoded.y;
        output[10 + 4 * i] = encoded.z;
        output[11 + 4 * i] = encoded.w;
    }
}
