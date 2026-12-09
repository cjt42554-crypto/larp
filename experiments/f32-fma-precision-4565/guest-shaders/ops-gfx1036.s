    .text
fmac_e32:
    v_mov_b32_e32 v0, v3
    v_fmac_f32_e32 v0, v1, v2
fmac_e64:
    v_mov_b32_e32 v0, v3
    v_fmac_f32_e64 v0, v1, v2
fma:
    v_fma_f32_e64 v0, v1, v2, v3
fma_neg:
    v_fma_f32_e64 v0, -v1, v2, -v3
fmamk:
    v_fmamk_f32 v0, v1, 0x3f800001, v3
fmaak:
    v_fmaak_f32 v0, v1, v2, 0xbf800002
explicit_mul_add:
    v_mul_f32_e32 v7, v1, v2
    v_add_f32_e32 v0, v7, v3
lane_pairs:
    v_mbcnt_lo_u32_b32 v6, -1, 0
    v_mbcnt_hi_u32_b32 v6, -1, v6
    v_lshrrev_b32_e32 v7, 5, v6
    v_lshlrev_b32_e32 v7, 31, v7
    v_xor_b32_e32 v1, v7, v1
    v_xor_b32_e32 v3, v7, v3
    v_fma_f32_e64 v0, v1, v2, v3
    v_lshlrev_b32_e32 v6, 2, v6
    buffer_store_dword v0, v6, s[8:11], 0 offen
