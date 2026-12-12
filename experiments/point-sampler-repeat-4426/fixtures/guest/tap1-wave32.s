.text
s_mov_b32 s5, 0
s_mov_b32 s7, 0
s_load_dwordx4 s[12:15], s[4:5], 0
s_load_dwordx8 s[16:23], s[6:7], s3
s_waitcnt lgkmcnt(0)
s_mov_b32 s24, 0x92
s_mov_b32 s25, 0x200000
s_mov_b32 s26, 0x04000000
s_mov_b32 s27, 0x80
v_mov_b32_e32 v7, s8
v_lshlrev_b32_e32 v7, 6, v7
v_add_nc_u32_e32 v7, v0, v7
v_lshlrev_b32_e32 v8, 2, v7
v_and_b32_e32 v9, 63, v7
v_lshrrev_b32_e32 v10, 6, v7
v_and_b32_e32 v10, 31, v10
v_add_nc_u32_e32 v9, 1, v9
v_add_nc_u32_e32 v10, 1, v10
v_cvt_f32_u32_e32 v1, v9
v_cvt_f32_u32_e32 v2, v10
v_mul_f32_e32 v1, s0, v1
v_mul_f32_e32 v2, s1, v2
v_mov_b32_e32 v3, s2
image_sample_l v11, v[1:3], s[16:23], s[24:27] dmask:0x1 dim:SQ_RSRC_IMG_2D
s_waitcnt vmcnt(0)
buffer_store_dword v11, v8, s[12:15], 0 offen
s_endpgm
