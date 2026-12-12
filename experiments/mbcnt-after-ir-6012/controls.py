"""Make narrowly scoped observation and negative-control builds in test exports."""
from pathlib import Path

VARIANTS=("live","literal","values","overwritten")


def change(text,old,new):
    if text.count(old)!=1:
        raise ValueError(old)
    return text.replace(old,new)


def control(path,arm):
    # clang-21 -cc1as -triple amdgcn-amd-amdhsa -target-cpu gfx1036 -show-encoding
    # v_mov_b32_e32 v0, 5 => 85 02 00 7e
    text=path.read_text()
    needle="            let lo_body = [0xD765_0000u32, 193 | ((128 + 5) << 9)];"
    if arm in ("literal","values"):
        text=change(text,needle,"            let lo_body = [0x7e00_0285u32];")
    elif arm=="overwritten":
        text=change(text,needle,needle[:-2]+", 0x7e00_0285];")
    elif arm!="live":
        raise ValueError(arm)
    assertion='''            assert!(
                lo_ops.iter().any(|op| op == "waveGetLaneIndex"),
                "single-thread v_mbcnt_lo must retain the lane-index operation: {lo_ops:?}"
            );'''
    record='''            let has_lane = lo_ops.iter().any(|op| op == "waveGetLaneIndex");
            eprintln!("CONTROL recorded={has_lane}");
            let dump = std::path::PathBuf::from(std::env::var_os("CTRL_DUMP").unwrap());
            std::fs::write(dump, &lo_shader.dxil).unwrap();'''
    text=change(text,assertion,record if arm=="values" else record+"\n"+assertion)
    path.write_text(text)
