// Slot zero in the translated shader's root resource space.
RWByteAddressBuffer word : register(u0, space1);
[numthreads(1,1,1)]
void compute(uint3 tid : SV_DispatchThreadID) { word.Store(0, tid.x + 7); }
[numthreads(1,1,1)]
void changed(uint3 tid : SV_DispatchThreadID) { word.Store(0, tid.x + 8); }
