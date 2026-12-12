.text
s_waitcnt lgkmcnt(0)
s_add_i32 s12, s2, s2
s_mov_b64 s[14:15], s[0:1]
s_lshl_b64 s[14:15], s[14:15], s15
v_add_nc_u32_e32 v5, s2, v2
v_mov_b32_e32 v62, v1
v_mov_b32_e32 v63, v5
v_mad_u32_u24 v62, v63, v62, v63
v_mad_u32_u24 v4, v62, 0x123, v62
v_mov_b32_e32 v6, s14
v_mov_b32_e32 v7, s15
v_lshlrev_b64 v[6:7], v7, v[6:7]
v_add_nc_u32_e32 v0, v4, v62
v_add_nc_u32_e32 v0, v0, v6
v_add_nc_u32_e32 v0, v0, v7
v_add_nc_u32_e32 v0, s12, v0
v_mov_b32_e32 v6, 0
ds_write2_b64 v6, v[4:5], v[4:5] offset1:1
s_waitcnt lgkmcnt(0)
ds_read2_b64 v[8:11], v6 offset1:1
s_waitcnt lgkmcnt(0)
v_add_nc_u32_e32 v0, v0, v8
v_add_nc_u32_e32 v0, v0, v9
v_add_nc_u32_e32 v0, v0, v10
v_add_nc_u32_e32 v0, v0, v11
v_cndmask_b32_e64 v0, v5, v0, s2
