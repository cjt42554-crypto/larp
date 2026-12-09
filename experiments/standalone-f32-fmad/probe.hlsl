cbuffer Operands : register(b0)
{
    uint4 bits;
};

RWByteAddressBuffer output : register(u0);

[numthreads(1, 1, 1)]
void main()
{
    float3 x = asfloat(bits.xyz);
#if PRECISE_SEPARATE
    precise float result = x.x * x.y + x.z;
#elif PRECISE_MAD
    precise float result = mad(x.x, x.y, x.z);
#else
    float result = mad(x.x, x.y, x.z);
#endif
    output.Store(bits.w, asuint(result));
}
