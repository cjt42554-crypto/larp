	.amdgcn_target "amdgcn-amd-amdhsa--gfx1036"
	.amdhsa_code_object_version 6
	.text
	.protected	med3_probe              ; -- Begin function med3_probe
	.globl	med3_probe
	.p2align	8
	.type	med3_probe,@function
med3_probe:                             ; @med3_probe
; %bb.0:
	s_load_dword s0, s[4:5], 0x10
	v_lshl_add_u32 v0, s6, 6, v0
	s_waitcnt lgkmcnt(0)
	v_cmp_gt_u32_e32 vcc, s0, v0
	s_and_saveexec_b64 s[0:1], vcc
	s_cbranch_execz .LBB0_2
; %bb.1:
	s_load_dwordx4 s[0:3], s[4:5], 0x0
	v_lshl_add_u32 v1, v0, 1, v0
	v_mov_b32_e32 v2, 0
	v_add_nc_u32_e32 v5, 1, v1
	v_mov_b32_e32 v6, v2
	v_lshlrev_b64 v[3:4], 2, v[1:2]
	v_add_nc_u32_e32 v1, 2, v1
	v_lshlrev_b64 v[5:6], 2, v[5:6]
	v_lshlrev_b64 v[7:8], 2, v[1:2]
	v_lshlrev_b32_e32 v1, 3, v0
	v_lshlrev_b64 v[0:1], 2, v[1:2]
	s_waitcnt lgkmcnt(0)
	v_add_co_u32 v3, vcc, s0, v3
	v_add_co_ci_u32_e64 v4, null, s1, v4, vcc
	v_add_co_u32 v5, vcc, s0, v5
	v_add_co_ci_u32_e64 v6, null, s1, v6, vcc
	v_add_co_u32 v7, vcc, s0, v7
	v_add_co_ci_u32_e64 v8, null, s1, v8, vcc
	s_clause 0x2
	global_load_dword v3, v[3:4], off
	global_load_dword v4, v[5:6], off
	global_load_dword v8, v[7:8], off
	v_mbcnt_lo_u32_b32 v5, -1, 0
	v_add_co_u32 v6, vcc, s2, v0
	v_add_co_ci_u32_e64 v7, null, s3, v1, vcc
	v_mbcnt_hi_u32_b32 v5, -1, v5
	s_waitcnt vmcnt(0)
	;;#ASMSTART
	s_setreg_imm32_b32 hwreg(HW_REG_MODE, 4, 2), 0
	s_nop 7
	s_setreg_imm32_b32 hwreg(HW_REG_MODE, 9, 1), 1
	s_nop 7
	v_med3_f32 v0, v3, v4, v8
	;;#ASMEND
	;;#ASMSTART
	v_min3_f32 v1, v3, v4, v8
	;;#ASMEND
	;;#ASMSTART
	s_getreg_b32 s0, hwreg(HW_REG_MODE)
	;;#ASMEND
	;;#ASMSTART
	v_min_f32_e32 v2, v3, v4
	;;#ASMEND
	;;#ASMSTART
	v_max_f32_e32 v3, v3, v4
	;;#ASMEND
	v_mov_b32_e32 v4, s0
	global_store_dwordx4 v[6:7], v[0:3], off
	;;#ASMSTART
	v_min_f32_e32 v0, v2, v8
	;;#ASMEND
	global_store_dword v[6:7], v0, off offset:16
	;;#ASMSTART
	v_min_f32_e32 v0, v3, v8
	;;#ASMEND
	;;#ASMSTART
	v_max_f32_e32 v3, v2, v0
	;;#ASMEND
	global_store_dwordx3 v[6:7], v[3:5], off offset:20
.LBB0_2:
	s_endpgm
	.section	.rodata,"a",@progbits
	.p2align	6, 0x0
	.amdhsa_kernel med3_probe
		.amdhsa_group_segment_fixed_size 0
		.amdhsa_private_segment_fixed_size 0
		.amdhsa_kernarg_size 20
		.amdhsa_user_sgpr_count 6
		.amdhsa_user_sgpr_private_segment_buffer 1
		.amdhsa_user_sgpr_dispatch_ptr 0
		.amdhsa_user_sgpr_queue_ptr 0
		.amdhsa_user_sgpr_kernarg_segment_ptr 1
		.amdhsa_user_sgpr_dispatch_id 0
		.amdhsa_user_sgpr_flat_scratch_init 0
		.amdhsa_user_sgpr_private_segment_size 0
		.amdhsa_wavefront_size32 0
		.amdhsa_uses_dynamic_stack 0
		.amdhsa_system_sgpr_private_segment_wavefront_offset 0
		.amdhsa_system_sgpr_workgroup_id_x 1
		.amdhsa_system_sgpr_workgroup_id_y 0
		.amdhsa_system_sgpr_workgroup_id_z 0
		.amdhsa_system_sgpr_workgroup_info 0
		.amdhsa_system_vgpr_workitem_id 0
		.amdhsa_next_free_vgpr 9
		.amdhsa_next_free_sgpr 7
		.amdhsa_reserve_vcc 1
		.amdhsa_reserve_flat_scratch 0
		.amdhsa_float_round_mode_32 0
		.amdhsa_float_round_mode_16_64 0
		.amdhsa_float_denorm_mode_32 3
		.amdhsa_float_denorm_mode_16_64 3
		.amdhsa_dx10_clamp 0
		.amdhsa_ieee_mode 0
		.amdhsa_fp16_overflow 0
		.amdhsa_workgroup_processor_mode 1
		.amdhsa_memory_ordered 1
		.amdhsa_forward_progress 1
		.amdhsa_shared_vgpr_count 0
		.amdhsa_exception_fp_ieee_invalid_op 0
		.amdhsa_exception_fp_denorm_src 0
		.amdhsa_exception_fp_ieee_div_zero 0
		.amdhsa_exception_fp_ieee_overflow 0
		.amdhsa_exception_fp_ieee_underflow 0
		.amdhsa_exception_fp_ieee_inexact 0
		.amdhsa_exception_int_div_zero 0
	.end_amdhsa_kernel
	.text
.Lfunc_end0:
	.size	med3_probe, .Lfunc_end0-med3_probe
                                        ; -- End function
	.set med3_probe.num_vgpr, 9
	.set med3_probe.num_agpr, 0
	.set med3_probe.numbered_sgpr, 7
	.set med3_probe.private_seg_size, 0
	.set med3_probe.uses_vcc, 1
	.set med3_probe.uses_flat_scratch, 0
	.set med3_probe.has_dyn_sized_stack, 0
	.set med3_probe.has_recursion, 0
	.set med3_probe.has_indirect_call, 0
	.section	.AMDGPU.csdata,"",@progbits
; Kernel info:
; codeLenInByte = 408
; TotalNumSgprs: 9
; NumVgprs: 9
; ScratchSize: 0
; MemoryBound: 0
; FloatMode: 240
; IeeeMode: 1
; LDSByteSize: 0 bytes/workgroup (compile time only)
; SGPRBlocks: 1
; VGPRBlocks: 2
; NumSGPRsForWavesPerEU: 9
; NumVGPRsForWavesPerEU: 9
; Occupancy: 16
; WaveLimiterHint : 0
; COMPUTE_PGM_RSRC2:SCRATCH_EN: 0
; COMPUTE_PGM_RSRC2:USER_SGPR: 6
; COMPUTE_PGM_RSRC2:TRAP_HANDLER: 0
; COMPUTE_PGM_RSRC2:TGID_X_EN: 1
; COMPUTE_PGM_RSRC2:TGID_Y_EN: 0
; COMPUTE_PGM_RSRC2:TGID_Z_EN: 0
; COMPUTE_PGM_RSRC2:TIDIG_COMP_CNT: 0
	.text
	.p2alignl 6, 3214868480
	.fill 48, 4, 3214868480
	.section	.AMDGPU.gpr_maximums,"",@progbits
	.set amdgpu.max_num_vgpr, 0
	.set amdgpu.max_num_agpr, 0
	.set amdgpu.max_num_sgpr, 0
	.text
	.type	__hip_cuid_1ffc2228fa5935a5,@object ; @__hip_cuid_1ffc2228fa5935a5
	.section	.bss,"aw",@nobits
	.globl	__hip_cuid_1ffc2228fa5935a5
__hip_cuid_1ffc2228fa5935a5:
	.byte	0                               ; 0x0
	.size	__hip_cuid_1ffc2228fa5935a5, 1

	.ident	"Ubuntu clang version 21.1.8 (6ubuntu1)"
	.section	".note.GNU-stack","",@progbits
	.addrsig
	.addrsig_sym __hip_cuid_1ffc2228fa5935a5
	.amdgpu_metadata
---
amdhsa.kernels:
  - .args:
      - .address_space:  global
        .offset:         0
        .size:           8
        .value_kind:     global_buffer
      - .address_space:  global
        .offset:         8
        .size:           8
        .value_kind:     global_buffer
      - .offset:         16
        .size:           4
        .value_kind:     by_value
    .group_segment_fixed_size: 0
    .kernarg_segment_align: 8
    .kernarg_segment_size: 20
    .max_flat_workgroup_size: 1024
    .name:           med3_probe
    .private_segment_fixed_size: 0
    .sgpr_count:     9
    .sgpr_spill_count: 0
    .symbol:         med3_probe.kd
    .uniform_work_group_size: 1
    .uses_dynamic_stack: false
    .vgpr_count:     9
    .vgpr_spill_count: 0
    .wavefront_size: 64
    .workgroup_processor_mode: 1
amdhsa.target:   amdgcn-amd-amdhsa--gfx1036
amdhsa.version:
  - 1
  - 2
...

	.end_amdgpu_metadata
