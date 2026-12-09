"""Assemble only synthetic FP/whole-wave shader review probes."""

from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parent / "cases"
PREFIX = [
    "v_mov_b32_e32 v1, s0", "v_mov_b32_e32 v2, s1", "v_mov_b32_e32 v3, s2",
    "v_mov_b32_e32 v4, s3", "v_mbcnt_lo_u32_b32 v8, -1, 0",
]
SKIP = [
    "v_cmp_lt_u32_e32 vcc_lo, 15, v8", "s_and_saveexec_b32 s12, vcc_lo",
    "s_cbranch_execz restore",
]
SET_IEEE_OFF = ["s_setreg_imm32_b32 hwreg(HW_REG_MODE, 9, 1), 0", "s_nop 7"]
SET_IEEE_ON = ["s_setreg_imm32_b32 hwreg(HW_REG_MODE, 9, 1), 1", "s_nop 7"]
SET_IEEE_SGPR = ["s_setreg_b32 hwreg(HW_REG_MODE, 9, 1), s3", "s_nop 7"]
SET_IEEE_S7 = ["s_setreg_b32 hwreg(HW_REG_MODE, 9, 1), s7", "s_nop 7"]
MED = "v_med3_f32 v4, v1, v2, v3"
RESTORE = ["restore:", "s_mov_b32 exec_lo, s12"]
DEFINED_MERGE = [*SET_IEEE_OFF, *SKIP, *SET_IEEE_ON, *RESTORE]
UNIFORM_MERGE = [
    "s_cmp_eq_u32 s3, 0", "s_cbranch_scc1 ieee_on", *SET_IEEE_OFF,
    "s_branch merge", "ieee_on:", *SET_IEEE_ON, "merge:",
]
READ_MODE = ["s_getreg_b32 s6, hwreg(HW_REG_MODE, 9, 1)", "v_mov_b32_e32 v5, s6"]
LOOP = [
    "s_and_b32 s7, s3, 1", "s_mov_b32 s13, 0", "mode_loop:", MED,
    "s_cmp_eq_u32 s13, s7", "s_cbranch_scc1 mode_loop_done", *SET_IEEE_ON,
    "s_mov_b32 s13, 1", "s_branch mode_loop", "mode_loop_done:",
]
REDUCE = [
    "v_cndmask_b32_e64 v4, 0, v8, s12",
    "v_add_nc_u32_dpp v4, v4, v4 quad_perm:[1,0,3,2]",
    "v_add_nc_u32_dpp v4, v4, v4 quad_perm:[2,3,0,1]",
    "v_add_nc_u32_dpp v4, v4, v4 row_half_mirror",
    "v_add_nc_u32_dpp v4, v4, v4 row_mirror",
    "v_permlanex16_b32 v5, v4, -1, -1",
    "v_add_nc_u32_e32 v4, v4, v5",
]
CASES = {
    "static-off-in-exec-region": [*SKIP, *SET_IEEE_OFF, MED, *RESTORE],
    "static-on-in-exec-region": [*SKIP, *SET_IEEE_ON, MED, *RESTORE],
    "unknown-merge-after-exec-region": [*SKIP, *SET_IEEE_ON, *RESTORE, MED],
    "defined-merge-after-exec-region": [*DEFINED_MERGE, MED],
    "defined-merge-finite-constant-med3": [*DEFINED_MERGE, "v_med3_f32 v4, 0, 1.0, 2.0"],
    "defined-merge-dead-med3": [*DEFINED_MERGE, "v_med3_f32 v5, v1, v2, v3"],
    "defined-merge-dead-readback": [*DEFINED_MERGE, "s_getreg_b32 s6, hwreg(HW_REG_MODE, 9, 1)"],
    "uniform-merge-med3": [*UNIFORM_MERGE, MED],
    "uniform-merge-med3-and-readback": [*UNIFORM_MERGE, MED, *READ_MODE],
    "dominating-runtime-med3-and-readback": [*SET_IEEE_SGPR, MED + " mul:2", *READ_MODE],
    "uniform-loop-med3-and-readback": [*SET_IEEE_OFF, *LOOP, *READ_MODE],
    "unknown-loop-exact-readback": [*LOOP, *READ_MODE],
    "exec-predicated-mode-source": [
        "s_mov_b32 s7, 0", *SKIP, "s_mov_b32 s7, 1", *RESTORE,
        *SET_IEEE_S7,
        "s_getreg_b32 s6, hwreg(HW_REG_MODE, 9, 1)", "v_mov_b32_e32 v4, s6",
    ],
    "exec-predicated-mode-readback": [
        *SET_IEEE_ON, "s_mov_b32 s6, 0", *SKIP,
        "s_getreg_b32 s6, hwreg(HW_REG_MODE, 9, 1)", *RESTORE, "v_mov_b32_e32 v4, s6",
    ],
    "exec-predicated-mode-through-vgpr": [
        "s_mov_b32 s7, 0", *SKIP, "s_mov_b32 s7, 1", *RESTORE,
        "v_mov_b32_e32 v9, s7", "v_readfirstlane_b32 s7, v9", *SET_IEEE_S7,
        "s_getreg_b32 s6, hwreg(HW_REG_MODE, 9, 1)", "v_mov_b32_e32 v4, s6",
    ],
    "exec-predicated-mode-through-vector-condition": [
        *SET_IEEE_OFF, "s_mov_b32 s7, 0", *SKIP, "s_mov_b32 s7, 31", *RESTORE,
        "v_cmp_lt_u32_e32 vcc_lo, s7, v8", "s_and_saveexec_b32 s12, vcc_lo",
        "s_cbranch_execz second_restore", *SET_IEEE_ON, "second_restore:", "s_mov_b32 exec_lo, s12",
        "s_getreg_b32 s6, hwreg(HW_REG_MODE, 9, 1)", "v_mov_b32_e32 v4, s6",
    ],
    "exec-predicated-mode-through-scalar-condition": [
        *SET_IEEE_OFF, "s_mov_b32 s7, 0", *SKIP, "s_mov_b32 s7, 31", *RESTORE,
        "s_cmp_eq_u32 s7, 31", "s_cbranch_scc0 mode_setup_done", *SET_IEEE_ON,
        "mode_setup_done:", "s_getreg_b32 s6, hwreg(HW_REG_MODE, 9, 1)", "v_mov_b32_e32 v4, s6",
    ],
    "vector-phi-mode-source-control": [
        "v_mov_b32_e32 v9, 0", *SKIP, "v_mov_b32_e32 v9, 1", *RESTORE,
        "v_readfirstlane_b32 s7, v9", *SET_IEEE_S7,
        "s_getreg_b32 s6, hwreg(HW_REG_MODE, 9, 1)", "v_mov_b32_e32 v4, s6",
    ],
    "unknown-merge-exact-readback": [*SKIP, *SET_IEEE_ON, *RESTORE, MED, *READ_MODE],
    "unrelated-mode-exact-readback": [
        "s_setreg_imm32_b32 hwreg(HW_REG_MODE, 8, 1), 1", "s_nop 7", MED, *READ_MODE,
    ],
    "missing-sgpr-mode-exact-readback": [
        "s_setreg_b32 hwreg(HW_REG_MODE, 9, 1), s20", "s_nop 7", MED, *READ_MODE,
    ],
    "partial-half-write-ieee-readback": [
        *SET_IEEE_ON, "s_setreg_imm32_b32 hwreg(HW_REG_MODE, 2, 1), 1", "s_nop 7", MED, *READ_MODE,
    ],
    "half-round-join": [
        "s_cmp_eq_u32 s3, 0", "s_cbranch_scc1 half_rtz",
        "s_setreg_imm32_b32 hwreg(HW_REG_MODE, 2, 8), 0x80", "s_nop 7", "s_branch half_join",
        "half_rtz:", "s_setreg_imm32_b32 hwreg(HW_REG_MODE, 2, 8), 0x83", "s_nop 7",
        "half_join:", "v_pk_add_f16 v4, v1, v2",
    ],
    "dead-mode-in-exec-region": [*SKIP, *SET_IEEE_SGPR, "v_mov_b32_e32 v4, v1", *RESTORE],
    "unrelated-mode-in-exec-region": [
        *SKIP, "s_setreg_imm32_b32 hwreg(HW_REG_MODE, 8, 1), 1", "s_nop 7", MED, *RESTORE,
    ],
    "whole-wave-control": [
        "v_cmp_lt_u32_e32 vcc_lo, 15, v8", "s_and_saveexec_b32 s14, vcc_lo",
        "s_or_saveexec_b32 s12, -1", "s_nop 7", *REDUCE,
        "s_mov_b32 exec_lo, s12", "s_mov_b32 exec_lo, s14",
    ],
    "whole-wave-dead-mode": [
        "v_cmp_lt_u32_e32 vcc_lo, 15, v8", "s_and_saveexec_b32 s14, vcc_lo",
        "s_or_saveexec_b32 s12, -1", *SET_IEEE_SGPR, *REDUCE,
        "s_mov_b32 exec_lo, s12", "s_mov_b32 exec_lo, s14",
    ],
    "whole-wave-finite-constant-med3": [
        "v_cmp_lt_u32_e32 vcc_lo, 15, v8", "s_and_saveexec_b32 s14, vcc_lo",
        "s_or_saveexec_b32 s12, -1", *SET_IEEE_SGPR, *REDUCE,
        "s_mov_b32 exec_lo, s12", "s_mov_b32 exec_lo, s14", "v_mov_b32_e32 v5, v4",
        "v_med3_f32 v4, 0, 1.0, 2.0",
    ],
}


def main():
    ROOT.mkdir(exist_ok=True)
    for name, body in CASES.items():
        for stage in ("ps", "cs"):
            two_results = name.endswith("-and-readback") or name.endswith("-exact-readback") or name in {
                "partial-half-write-ieee-readback", "whole-wave-finite-constant-med3",
            }
            if stage == "cs":
                prologue = ["s_mov_b32 s5, 0", "s_load_dwordx4 s[8:11], s[4:5], 0", "s_waitcnt lgkmcnt(0)"]
                out = "buffer_store_dwordx2 v[4:5], off, s[8:11], 0" if two_results else "buffer_store_dword v4, off, s[8:11], 0"
            else:
                prologue = []
                out = "exp mrt0 v4, v5, v4, v5 done vm" if two_results else "exp mrt0 v4, v4, v4, v4 done vm"
            stem = ROOT / f"{name}-{stage}"
            stem.with_suffix(".s").write_text("\n".join([".text", *prologue, *PREFIX, *body, out, "s_endpgm", ""]))
            subprocess.run([
                "clang", "-target", "amdgcn-amd-amdhsa", "-mcpu=gfx1036", "-mno-wavefrontsize64",
                "-c", stem.with_suffix(".s"), "-o", stem.with_suffix(".o"),
            ], check=True)
            subprocess.run([
                "objcopy", "-I", "elf64-little", "--dump-section",
                f".text={stem.with_suffix('.gcn')}", stem.with_suffix(".o"),
            ], check=True)


if __name__ == "__main__":
    main()
