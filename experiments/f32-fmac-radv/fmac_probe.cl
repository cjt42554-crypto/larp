__kernel __attribute__((reqd_work_group_size(64, 1, 1)))
void fmac_probe(__global const uint *triples, __global uint *results, uint count)
{
    uint i = 64 * __builtin_amdgcn_workgroup_id_x() + __builtin_amdgcn_workitem_id_x();
    if (i >= count) {
        return;
    }

    float a = as_float(triples[3 * i]);
    float b = as_float(triples[3 * i + 1]);
    float c = as_float(triples[3 * i + 2]);

    float legacy_fused = c;
    __asm__ volatile("v_fmac_legacy_f32_e32 %0, %1, %2"
                     : "+v"(legacy_fused) : "v"(a), "v"(b));

    float regular_fused = c;
    __asm__ volatile("v_fmac_f32_e32 %0, %1, %2"
                     : "+v"(regular_fused) : "v"(a), "v"(b));

    float product;
    __asm__ volatile("v_mul_legacy_f32_e32 %0, %1, %2"
                     : "=v"(product) : "v"(a), "v"(b));
    float separate;
    __asm__ volatile("v_add_f32_e32 %0, %1, %2"
                     : "=v"(separate) : "v"(product), "v"(c));

    results[3 * i] = as_uint(legacy_fused);
    results[3 * i + 1] = as_uint(regular_fused);
    results[3 * i + 2] = as_uint(separate);
}
