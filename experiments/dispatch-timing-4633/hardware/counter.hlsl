#define TEST_ROOT "RootConstants(num32BitConstants=1,b0),UAV(u0)"
cbuffer Label : register(b0) { uint label; }
RWByteAddressBuffer output_words : register(u0);
[RootSignature(TEST_ROOT)]
[numthreads(1, 1, 1)]
void main(uint3 group : SV_GroupID) {
    uint3 last = uint3((label >> 8) & 3u, (label >> 10) & 3u, (label >> 12) & 1u);
    if (all(group == last)) {
        output_words.Store(4 * (label & 255u), 0xcafe0000u | label);
    }
}
