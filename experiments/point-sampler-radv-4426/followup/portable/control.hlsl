// SPDX-License-Identifier: GPL-3.0-or-later
cbuffer Coordinates : register(b0, space0) {
    uint4 inputBits;
};

SamplerState pointSampler : register(s0, space0);

[numthreads(1, 1, 1)]
void main() {
    Texture2D<float> source = ResourceDescriptorHeap[1];
    RWByteAddressBuffer result = ResourceDescriptorHeap[0];
    float2 uv = asfloat(inputBits.xy);
#if POINT_PROBE
    uint width, height, levels;
    source.GetDimensions(inputBits.w, width, height, levels);
    float2 size = float2(width, height);
#if POINT_PROBE == 1
    uv += 0.001953125 / size;
#else
    precise float2 scaled = uv * size;
    precise float2 shifted = scaled + 0.001953125;
    uv = (floor(shifted) + 0.5) / size;
#endif
#endif
    float value = source.SampleLevel(pointSampler, uv, asfloat(inputBits.z));
    result.Store(0, asuint(value));
}
