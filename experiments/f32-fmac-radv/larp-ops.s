    .text
    v_mov_b32_e32 v0, v3
    v_fmac_legacy_f32_e32 v0, v1, v2
    v_fmac_f32_e32 v0, v1, v2
    v_mul_legacy_f32_e32 v7, v1, v2
    v_add_f32_e32 v0, v7, v3
