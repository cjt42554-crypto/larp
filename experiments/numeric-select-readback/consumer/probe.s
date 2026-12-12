.text
s_waitcnt lgkmcnt(0)
v_mov_b32_e32 v1, 13
v_mov_b32_e32 v2, 29
v_cndmask_b32_e64 v3, v1, v2, s2
v_lshlrev_b32_e32 v5, 2, v0
buffer_store_dword v3, v5, s[8:11], 0 offen
