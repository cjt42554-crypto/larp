// Dispatch binary16 operands as raw words so their encodings reach the ISA.
__kernel __attribute__((reqd_work_group_size(64, 1, 1)))
void half_probe(__global const uint *input, __global uint *out, uint count)
{
    uint i = 64 * __builtin_amdgcn_workgroup_id_x() + __builtin_amdgcn_workitem_id_x();
    if (i >= count) {
        return;
    }
    uint pa = input[3 * i];
    uint pb = input[3 * i + 1];
    uint pc = input[3 * i + 2];
    uint a = pa & 0xffff;
    uint b = pb & 0xffff;
    uint c = pc & 0xffff;
    uint fma;
    uint fmac = c;
    uint packed;
    uint mode;
    __asm__ volatile("s_getreg_b32 %0, hwreg(HW_REG_MODE,0,10)" : "=s"(mode));
    __asm__ volatile("v_fma_f16_e64 %0, %1, %2, %3"
                     : "=v"(fma) : "v"(a), "v"(b), "v"(c));
    __asm__ volatile("v_fmac_f16_e32 %0, %1, %2"
                     : "+v"(fmac) : "v"(a), "v"(b));
    __asm__ volatile("v_pk_fma_f16 %0, %1, %2, %3 op_sel_hi:[1,1,1]"
                     : "=v"(packed) : "v"(pa), "v"(pb), "v"(pc));
    out[4 * i] = fma & 0xffff;
    out[4 * i + 1] = fmac & 0xffff;
    out[4 * i + 2] = packed;
    out[4 * i + 3] = mode;
}

// Establish the active rounding and input/output denormal behavior independently
// with add and multiply. Scalar results come from the low input halves.
__kernel __attribute__((reqd_work_group_size(64, 1, 1)))
void half_controls(__global const uint *input, __global uint *out, uint count)
{
    uint i = 64 * __builtin_amdgcn_workgroup_id_x() + __builtin_amdgcn_workitem_id_x();
    if (i >= count) {
        return;
    }
    uint pa = input[2 * i];
    uint pb = input[2 * i + 1];
    uint a = pa & 0xffff;
    uint b = pb & 0xffff;
    uint add;
    uint mul;
    uint padd;
    uint pmul;
    uint mode;
    __asm__ volatile("s_getreg_b32 %0, hwreg(HW_REG_MODE,0,10)" : "=s"(mode));
    __asm__ volatile("v_add_f16_e32 %0, %1, %2" : "=v"(add) : "v"(a), "v"(b));
    __asm__ volatile("v_mul_f16_e32 %0, %1, %2" : "=v"(mul) : "v"(a), "v"(b));
    __asm__ volatile("v_pk_add_f16 %0, %1, %2 op_sel_hi:[1,1]" : "=v"(padd) : "v"(pa), "v"(pb));
    __asm__ volatile("v_pk_mul_f16 %0, %1, %2 op_sel_hi:[1,1]" : "=v"(pmul) : "v"(pa), "v"(pb));
    out[5 * i] = add & 0xffff;
    out[5 * i + 1] = mul & 0xffff;
    out[5 * i + 2] = padd;
    out[5 * i + 3] = pmul;
    out[5 * i + 4] = mode;
}
