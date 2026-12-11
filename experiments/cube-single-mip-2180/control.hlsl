// SPDX-License-Identifier: GPL-3.0-or-later
cbuffer Inputs : register(b0) { uint4 words; }
SamplerState point_mips : register(s0);

[numthreads(1, 1, 1)]
void main()
{
    TextureCube<float> image = ResourceDescriptorHeap[1];
    RWByteAddressBuffer output = ResourceDescriptorHeap[0];
    float x = asfloat(words.z) == 0.0 ? 1.0 : -1.0;
    float value = image.SampleLevel(point_mips, float3(x, 0.0, 0.0), asfloat(words.w));
    output.Store(0, asuint(value));
}
