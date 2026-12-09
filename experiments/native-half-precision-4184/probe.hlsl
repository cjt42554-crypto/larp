cbuffer Operands : register(b0, space0)
{
    uint4 bits;
};

[WaveSize(TEST_WAVE)]
[numthreads(1, 1, 1)]
void main()
{
    half a = asfloat16(uint16_t(bits.x));
    half b = asfloat16(uint16_t(bits.y));
    half c = asfloat16(uint16_t(bits.z));
#if PRECISE_SEPARATE
    precise half result = a * b + c;
#elif PRECISE_MAD
    precise half result = mad(a, b, c);
#else
    half result = mad(a, b, c);
#endif
    RWByteAddressBuffer output = ResourceDescriptorHeap[0];
    output.Store(0, uint(asuint16(result)));
}
