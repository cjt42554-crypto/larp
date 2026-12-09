cbuffer Coordinates : register(b0, space0) {
    uint4 inputBits;
};

SamplerState pointSampler : register(s0, space0);

[numthreads(1, 1, 1)]
void main() {
    Texture2D<float> source = ResourceDescriptorHeap[1];
    RWByteAddressBuffer result = ResourceDescriptorHeap[0];
    float value = source.SampleLevel(pointSampler, asfloat(inputBits.xy), asfloat(inputBits.z));
    result.Store(0, asuint(value));
}
