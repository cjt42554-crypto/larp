#ifndef OUT_MOD
#define OUT_MOD 0
#endif

struct RasterVertex {
    float4 attribute : TEXCOORD0;
    float4 position : SV_Position;
};

RasterVertex vs_main(uint vertex : SV_VertexID) {
    const float2 corners[3] = { float2(-1.0, 1.0), float2(3.0, 1.0), float2(-1.0, -3.0) };
    const float2 p = corners[vertex];
    RasterVertex result;
    result.position = float4(p, 0.5, 1.0);
#if FIELD == 1
    const float h = 1.0 / 1024.0;
    const float value = 1.0 + h * (1.0 + p.x) + (h * 0.5) * (p.y - 1.0);
#elif FIELD == 2
    const float value = (1.0 + p.x + p.y) * (1.0 / 16777216.0);
#else
    const float value = 0.75 + p.x + 0.25 * p.y;
#endif
    result.attribute = float4(value, 0.0, 0.0, 0.0);
    return result;
}

[maxvertexcount(3)]
void gs_main(triangle RasterVertex input[3], inout TriangleStream<RasterVertex> stream) {
    [unroll]
    for (int i = 0; i < 3; ++i) {
        stream.Append(input[i]);
    }
}

float4 ps_main(RasterVertex input) : SV_Target0 {
    precise float value = input.attribute.x;
    const float scale[4] = {1.0, 2.0, 4.0, 0.5};
    precise float scaled = value * scale[OUT_MOD];
#if OUT_CLAMP
    scaled = saturate(scaled);
#endif
    const uint bits = f32tof16(scaled);
#if OUT_HIGH
    const uint lo = 0x1234;
    const uint hi = bits;
#else
    const uint lo = bits;
    const uint hi = 0xbeef;
#endif
    return float4(float(lo), float(hi), value, 1.0);
}
