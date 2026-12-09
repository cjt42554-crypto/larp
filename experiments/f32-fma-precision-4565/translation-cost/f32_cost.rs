// SPDX-License-Identifier: GPL-3.0-or-later
//! Translates small synthetic GFX10 compute shaders without creating a GPU device.

use std::{env, fs, hint::black_box, time::Instant};

use crate::{
    dxbc::Container,
    native::{
        ComputeIo, HwStage, NativeProgram, ResourceType, RootParam, RootType, StageIo, UsedResource,
    },
    spill,
};

fn vgpr(reg: u8) -> u16 {
    256 + u16::from(reg)
}

fn mov(dst: u8, src: u16) -> u32 {
    0x7e00_0200 | u32::from(dst) << 17 | u32::from(src)
}

fn vop2(op: u8, dst: u8, src0: u16, src1: u8) -> u32 {
    u32::from(op) << 25 | u32::from(dst) << 17 | u32::from(src1) << 9 | u32::from(src0)
}

fn vop3(op: u16, dst: u8, a: u8, b: u8, c: u8) -> [u32; 2] {
    [
        0x35 << 26 | u32::from(op) << 16 | u32::from(dst),
        u32::from(vgpr(a)) | u32::from(vgpr(b)) << 9 | u32::from(vgpr(c)) << 18,
    ]
}

fn fixture(name: &str) -> NativeProgram {
    // Save group ID before using s5 as the high dword of the descriptor table.
    let mut code = vec![mov(8, 5), 0xbe85_0380, 0xf408_0202, 125 << 25];
    code.push(vop2(0x1a, 8, 128 + 6, 8)); // v8 = group * 64.
    code.push(vop2(0x1c, 8, vgpr(0), 8)); // v8 += local thread ID.
    code.push(vop2(0x1a, 9, 128 + 4, 8)); // v9 = byte offset for four dwords.
    for i in 0..3u8 {
        code.push(mov(i + 1, u16::from(i)));
    }
    for (dst, src) in (4..8).zip([2, 3, 0, 1]) {
        code.push(mov(dst, src));
    }

    match name {
        "fmac4" => {
            for src in [2, 3, 2, 3] {
                code.push(vop2(0x2b, 4, vgpr(1), src));
            }
        }
        "fma16" => {
            for (a, b) in [(1, 2), (1, 3), (2, 3), (3, 1)] {
                for dst in 4..8 {
                    code.extend(vop3(0x14b, dst, a, b, dst));
                }
            }
        }
        "mixed8" => {
            code.push(vop2(0x2b, 4, vgpr(1), 2));
            code.extend(vop3(0x14b, 5, 1, 2, 5));
            // v_fmamk / v_fmaak, whose immediate words cannot be VGPRs.
            code.extend([vop2(0x2c, 6, vgpr(1), 3), 0x3f80_0001]);
            code.extend([vop2(0x2d, 7, vgpr(1), 2), 0x3f00_0001]);
            code.push(vop2(0x1f, 4, vgpr(2), 3)); // v_mac_f32.
            code.extend(vop3(0x141, 5, 2, 3, 5)); // v_mad_f32.
            code.push(vop2(0x08, 6, vgpr(2), 6));
            code.push(vop2(0x03, 7, vgpr(3), 7));
        }
        "unfused" => {
            code.push(vop2(0x1f, 4, vgpr(1), 2));
            code.extend(vop3(0x141, 5, 1, 2, 5));
            code.push(vop2(0x08, 6, vgpr(1), 6));
            code.push(vop2(0x03, 6, vgpr(2), 6));
            code.push(vop2(0x06, 7, vgpr(2), 3)); // v_mac_legacy_f32.
        }
        "integer" => {
            for dst in 4..8 {
                code.push(vop2(0x1d, dst, vgpr(8), dst));
                code.push(vop2(0x1b, dst, vgpr(1), dst));
            }
        }
        _ => panic!("unknown fixture {name}"),
    }

    // buffer_store_dwordx4 v[4:7], v9, s[8:11], 0 offen; s_endpgm.
    code.extend([0xe078_1000, 0x8002_0409, 0xbf81_0000]);
    NativeProgram {
        stage: HwStage::Cs,
        wave64: true,
        vgprs: 12,
        layout: vec![
            RootParam {
                root: RootType::Constants,
                table_offset_dwords: 0,
                sgprs: 4,
                base_register: 0,
                user_data: 0,
                slot: 0,
            },
            RootParam {
                root: RootType::Table,
                table_offset_dwords: 0,
                sgprs: 1,
                base_register: 0,
                user_data: 4,
                slot: 1,
            },
        ],
        used: vec![UsedResource {
            kind: ResourceType::Uav,
            root: RootType::Table,
            table_offset_dwords: 0,
            lower_bound: 0,
            stride: 0,
            dwords: 4,
            user_data: 4,
            slot: 1,
        }],
        io: StageIo::Cs(ComputeIo {
            rsrc2: (5 << 1) | (1 << 7),
            threads: [64, 1, 1],
        }),
        code: code.into_iter().flat_map(u32::to_le_bytes).collect(),
    }
}

fn translate(container: &Container, native: &NativeProgram) -> Vec<u8> {
    let program = spill::build(native).expect("build production GFX10 IR");
    super::translate_built(container, native, &program)
        .expect("translate synthetic GFX10 program")
        .dxil
}

pub fn run() {
    let mut args = env::args_os().skip(1);
    let case = args
        .next()
        .expect("fixture name")
        .into_string()
        .expect("UTF-8 fixture name");
    let repeats: u32 = args
        .next()
        .expect("repeats")
        .to_str()
        .unwrap()
        .parse()
        .expect("repeat count");
    let output = args.next();
    assert!(args.next().is_none());

    super::set_host_nvidia(false);
    super::set_host_max_wave(64);
    let native = fixture(&case);
    let digest: [u8; 16] = blake3::hash(&native.code).as_bytes()[..16]
        .try_into()
        .unwrap();
    let container = Container {
        digest,
        version: (0, 0),
        size: 0,
        parts: Vec::new(),
        raw: &[],
    };

    let start = Instant::now();
    let cold = black_box(translate(black_box(&container), black_box(&native)));
    let first = start.elapsed().as_nanos();
    for _ in 0..16 {
        black_box(translate(black_box(&container), black_box(&native)));
    }
    let start = Instant::now();
    for _ in 0..repeats {
        black_box(translate(black_box(&container), black_box(&native)));
    }
    let warmed = start.elapsed().as_nanos();
    assert_eq!(
        cold,
        translate(&container, &native),
        "deterministic translation in one process"
    );
    let digest = blake3::hash(&cold);
    println!(
        "{case}\t{first}\t{repeats}\t{warmed}\t{}\t{digest}",
        cold.len()
    );
    if let Some(path) = output {
        fs::write(path, cold).expect("save translated DXIL");
    }
}
