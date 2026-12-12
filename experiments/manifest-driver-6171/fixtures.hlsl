// Synthetic descriptor inputs. No textures or application data are required.
#define GFX_ROOT "RootFlags(0)"
#define OTHER_ROOT "RootConstants(num32BitConstants=1,b0)"
#define COMPUTE_ROOT "UAV(u0)"
struct Vertex { float4 position : SV_Position; };
Vertex corner(uint index) {
    Vertex result;
    result.position = float4(float(index == 1), float(index == 2), 0.0, 1.0);
    return result;
}
Vertex vertex(uint id : SV_VertexID) { return corner(id); }
float4 pixel() : SV_Target { return float4(0.25, 0.5, 0.75, 1); }
float4 alternate() : SV_Target { return float4(0.75, 0.5, 0.25, 1); }
[maxvertexcount(3)]
void geometry(triangle Vertex input[3], inout TriangleStream<Vertex> stream) {
    stream.Append(input[0]);
    stream.Append(input[1]);
    stream.Append(input[2]);
    stream.RestartStrip();
}
[outputtopology("triangle")]
[numthreads(1,1,1)]
void triangles(out vertices Vertex verts[3], out indices uint3 tris[1]) {
    SetMeshOutputCounts(3, 1);
    verts[0] = corner(0);
    verts[1] = corner(1);
    verts[2] = corner(2);
    tris[0] = uint3(0, 1, 2);
}
RWByteAddressBuffer output_word : register(u0);
[numthreads(1,1,1)]
void compute(uint3 tid : SV_DispatchThreadID) {
    output_word.Store(0, tid.x + 7);
}
[numthreads(1,1,1)]
void alternate_compute(uint3 tid : SV_DispatchThreadID) {
    output_word.Store(0, tid.x + 8);
}
