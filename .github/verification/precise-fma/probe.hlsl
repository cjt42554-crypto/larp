cbuffer Operands : register(b0, space0)
{
    uint4 bits;
};

[numthreads(1, 1, 1)]
void main()
{
    float3 values = asfloat(bits.xyz);
#if PRECISE_SEPARATE
    precise float result = values.x * values.y + values.z;
#elif PRECISE_MAD
    precise float result = mad(values.x, values.y, values.z);
#else
    float result = mad(values.x, values.y, values.z);
#endif
    RWByteAddressBuffer output = ResourceDescriptorHeap[0];
    output.Store(0, asuint(result));
}
