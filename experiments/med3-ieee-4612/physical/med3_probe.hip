// SPDX-License-Identifier: GPL-3.0-or-later
// Device-only HIP source. Operand and result words keep their raw f32 bits.

static __attribute__((device)) inline unsigned min_bits(unsigned a, unsigned b) {
    unsigned r;
    __asm__ volatile("v_min_f32_e32 %0, %1, %2" : "=v"(r) : "v"(a), "v"(b));
    return r;
}

static __attribute__((device)) inline unsigned max_bits(unsigned a, unsigned b) {
    unsigned r;
    __asm__ volatile("v_max_f32_e32 %0, %1, %2" : "=v"(r) : "v"(a), "v"(b));
    return r;
}

extern "C" __attribute__((global)) void med3_probe(const unsigned *triples, unsigned *out, unsigned count) {
    const unsigned i = 64 * __builtin_amdgcn_workgroup_id_x() + __builtin_amdgcn_workitem_id_x();
    if (i >= count) {
        return;
    }

    const unsigned a = triples[3 * i];
    const unsigned b = triples[3 * i + 1];
    const unsigned c = triples[3 * i + 2];
    unsigned med, min3, mode;
    __asm__ volatile("v_med3_f32 %0, %1, %2, %3" : "=v"(med) : "v"(a), "v"(b), "v"(c));
    __asm__ volatile("v_min3_f32 %0, %1, %2, %3" : "=v"(min3) : "v"(a), "v"(b), "v"(c));
    __asm__ volatile("s_getreg_b32 %0, hwreg(HW_REG_MODE)" : "=s"(mode));

    // Prove the physical lane width in the readback as well as in the descriptor.
    unsigned lane = __builtin_amdgcn_mbcnt_lo(0xffffffffu, 0u);
#ifdef PROBE_WAVE64
    lane = __builtin_amdgcn_mbcnt_hi(0xffffffffu, lane);
#endif
    const unsigned lo = min_bits(a, b);
    const unsigned hi = max_bits(a, b);
    out[8 * i] = med;
    out[8 * i + 1] = min3;
    out[8 * i + 2] = lo;
    out[8 * i + 3] = hi;
    out[8 * i + 4] = min_bits(lo, c);
    out[8 * i + 5] = max_bits(lo, min_bits(hi, c));
    out[8 * i + 6] = mode;
    out[8 * i + 7] = lane;
}
