// SPDX-License-Identifier: MIT
// AMDHSA kernargs are two pointers and a dispatch-uniform IEEE bit (20 bytes).
// User SGPRs s[0:1] hold the kernarg pointer; s2 and v0 hold the group and local X IDs.
// The HIP host launches exactly 2 x 64 workitems over 128 input/output rows.

.amdgcn_target "amdgcn-amd-amdhsa--gfx1036"
.amdhsa_code_object_version 6

.macro dispatch_probe kernel, wave32, initial_ieee
    .text
    .p2align 8
    .globl \kernel
    .type \kernel, @function
\kernel:
    // First machine instruction in each wave, before any fixture state change.
    s_getreg_b32 s3, hwreg(HW_REG_MODE)
    s_load_dwordx4 s[4:7], s[0:1], 0x0
    s_load_dword s8, s[0:1], 0x10
    v_lshl_add_u32 v1, s2, 6, v0
    v_lshlrev_b32_e32 v2, 4, v1
    v_lshlrev_b32_e32 v3, 6, v1
    s_waitcnt lgkmcnt(0)
    global_load_dwordx4 v[4:7], v2, s[4:5]
    s_waitcnt vmcnt(0)

    // The scalar argument selects MODE.IEEE at dispatch time.
    // Allow the documented same-register write/read hazard to clear.
    s_setreg_b32 hwreg(HW_REG_MODE, 9, 1), s8
    s_nop 7
    s_getreg_b32 s9, hwreg(HW_REG_MODE)
    v_med3_f32 v8, v4, v5, v6

    global_store_dwordx4 v3, v[4:7], s[6:7]
    v_mov_b32_e32 v9, s3
    v_mov_b32_e32 v10, s9
    v_mov_b32_e32 v11, s8
    global_store_dwordx4 v3, v[8:11], s[6:7] offset:16

    v_mbcnt_lo_u32_b32 v12, -1, 0
    .if \wave32 == 0
        v_mbcnt_hi_u32_b32 v12, -1, v12
    .endif
    v_mov_b32_e32 v13, v0
    v_mov_b32_e32 v14, s2
    v_mov_b32_e32 v15, v1
    global_store_dwordx4 v3, v[12:15], s[6:7] offset:32
    s_waitcnt_vscnt null, 0
    s_endpgm
    .size \kernel, . - \kernel

    .rodata
    .p2align 6
    .amdhsa_kernel \kernel
        .amdhsa_group_segment_fixed_size 0
        .amdhsa_private_segment_fixed_size 0
        .amdhsa_kernarg_size 20
        .amdhsa_user_sgpr_count 2
        .amdhsa_user_sgpr_kernarg_segment_ptr 1
        .amdhsa_system_sgpr_workgroup_id_x 1
        .amdhsa_system_vgpr_workitem_id 0
        .amdhsa_workgroup_processor_mode 1
        .amdhsa_wavefront_size32 \wave32
        .amdhsa_next_free_sgpr 10
        .amdhsa_next_free_vgpr 16
        .amdhsa_reserve_vcc 0
        .amdhsa_float_round_mode_32 0
        .amdhsa_float_round_mode_16_64 0
        .amdhsa_float_denorm_mode_32 0
        .amdhsa_float_denorm_mode_16_64 3
        .amdhsa_dx10_clamp 0
        .amdhsa_ieee_mode \initial_ieee
        .amdhsa_fp16_overflow 0
    .end_amdhsa_kernel
.endm

dispatch_probe med3_w32_i0, 1, 0
dispatch_probe med3_w32_i1, 1, 1
dispatch_probe med3_w64_i0, 0, 0
dispatch_probe med3_w64_i1, 0, 1
