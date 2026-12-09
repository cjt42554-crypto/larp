//! Synthetic GFX10 programs through the production IR and DXIL compiler.

use std::env;
use std::fs;
use std::hint::black_box;
use std::io::{BufRead, Write};
use std::path::Path;
use std::time::Instant;

use crate::{
    dxbc, io, ir,
    native::{
        ComputeIo, HwStage, NativeProgram, ResourceType, RootParam, RootType, StageIo, UsedResource,
    },
    resource, structure,
};

const MED3: [u32; 2] = [0xd557_0000, 0x040e_0501];
const BOUNDS: [u32; 2] = [0xd557_0000, 0x03c9_e701];
const S_ENDPGM: u32 = 0xbf81_0000;

fn vgpr(reg: u8) -> u32 {
    256 + u32::from(reg)
}

fn mov(dst: u8, src: u32) -> u32 {
    0x7e00_0200 | u32::from(dst) << 17 | src
}

fn binary(op: u32, dst: u8, first: u8, second: u8) -> u32 {
    op << 25 | u32::from(dst) << 17 | u32::from(second) << 9 | vgpr(first)
}

fn mode(offset: u32, width: u32, value: u32) -> [u32; 3] {
    let hwreg = 1 | offset << 6 | (width - 1) << 11;
    [0xba80_0000 | hwreg, value, 0xbf80_0007]
}

fn select_mode(on: [u32; 3], off: [u32; 3]) -> Vec<u32> {
    let mut code = vec![0xbf06_8000, 0xbf84_0004]; // s0 == 0, else branch.
    code.extend(on);
    code.push(0xbf82_0003); // Skip the false arm.
    code.extend(off);
    code
}

fn median(prefix: &[u32], operands: [u32; 2]) -> Vec<u32> {
    let mut words = prefix.to_vec();
    words.extend(operands);
    words
}

fn body(case: &str) -> Vec<u32> {
    let on = mode(9, 1, 1);
    let off = mode(9, 1, 0);
    match case {
        "scalar-int" => vec![0x8006_0100, mov(0, 6)], // s_add_u32 s6, s0, s1
        "float-alu" => vec![binary(8, 4, 1, 2), binary(3, 0, 4, 3)],
        "mixed-diamond" => vec![
            0xbf06_8000,
            0xbf84_0003,
            binary(8, 4, 1, 2),
            binary(3, 0, 4, 3),
            0xbf82_0002,
            binary(3, 4, 2, 3),
            binary(0x1d, 0, 1, 4),
        ],
        "mixed-loop" => vec![
            0xbe8c_0380,
            mov(0, vgpr(1)),
            binary(3, 0, 0, 2),
            binary(0x1d, 0, 0, 3),
            0x800c_810c,
            0xbf0a_830c,
            0xbf85_fffb,
        ],
        "half-mode-join" => {
            let mut words = select_mode(mode(2, 8, 0x83), mode(2, 8, 0x80));
            words.push(binary(0x35, 0, 1, 2));
            words
        }
        "med3-unknown" => MED3.to_vec(),
        "med3-off" => median(&off, MED3),
        "med3-on" => median(&on, MED3),
        "med3-on-clamp" => median(&on, [MED3[0] | 1 << 15, MED3[1]]),
        "med3-on-omod" => median(&on, [MED3[0], MED3[1] | 1 << 27]),
        "med3-off-clamp" => median(&off, [MED3[0] | 1 << 15, MED3[1]]),
        "med3-bound-unknown" => BOUNDS.to_vec(),
        "med3-bound-on" => median(&on, BOUNDS),
        "med3-mode-join" => median(&select_mode(on, off), MED3),
        "med3-runtime" => median(&[0xb983_0241, 0xbf80_0007], MED3),
        "unused-mode-write" => vec![0xb983_0241, 0xbf80_0007, binary(8, 4, 1, 2), binary(3, 0, 4, 3)],
        "mixed-long-straight-line" => (0..64).flat_map(|_| [binary(8, 4, 1, 2), binary(3, 0, 4, 1), binary(0x1d, 1, 0, 3)]).collect(),
        _ => panic!("unrecognized shader fixture {case}"),
    }
}

fn program(case: &str, wave: u32) -> NativeProgram {
    let mut code = vec![0xbe85_0380, 0xf408_0202, 125 << 25];
    code.extend([mov(1, 0), mov(2, 1), mov(3, 2)]);
    code.extend(body(case));
    code.extend([0xe070_0000, 0x8002_0000, S_ENDPGM]); // buffer_store_dword v0, s[8:11]
    NativeProgram {
        stage: HwStage::Cs,
        wave64: wave == 64,
        vgprs: 8,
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
            rsrc2: 5 << 1,
            threads: [1, 1, 1],
        }),
        code: code.into_iter().flat_map(u32::to_le_bytes).collect(),
    }
}

fn translate(native: &NativeProgram) -> Vec<u8> {
    let program = ir::build(&native.code, native.wave64, native.vgprs).unwrap();
    let structured = structure::structure(&program).unwrap();
    let resources =
        resource::track(&program, &native.layout, native.stage, Some(&structured)).unwrap();
    let shader_io = io::raise(&program, native).unwrap();
    let container = dxbc::Container {
        digest: [0; 16],
        version: (0, 0),
        size: 0,
        parts: Vec::new(),
        raw: &[],
    };
    super::emit(
        &container,
        native,
        &program,
        &structured,
        &shader_io,
        &resources,
    )
    .unwrap()
    .dxil
}

pub fn run() {
    let args: Vec<_> = env::args().collect();
    let [_, case, profile, mask, output] = args.as_slice() else {
        panic!("expected CASE PROFILE MASK DXIL_OUTPUT");
    };
    let (nvidia, wave) = match profile.as_str() {
        "nvidia32" => (true, 32),
        "amd64" => (false, 64),
        _ => panic!("unrecognized host profile {profile}"),
    };
    super::set_host_nvidia(nvidia);
    super::set_host_max_wave(wave);
    assert_eq!(super::host_float_bits(), mask.parse::<u32>().unwrap());
    let native = program(case, wave);
    let expected = translate(&native);
    fs::write(Path::new(output), &expected).unwrap();
    for _ in 0..64 {
        assert_eq!(translate(&native), expected);
    }
    let mut stdout = std::io::stdout().lock();
    writeln!(stdout, "READY\t{}\t{}", expected.len(), native.code.len()).unwrap();
    stdout.flush().unwrap();
    for line in std::io::stdin().lock().lines() {
        let line = line.unwrap();
        if line == "check" {
            assert_eq!(translate(&native), expected);
            writeln!(stdout, "IDENTICAL").unwrap();
        } else {
            let count = line.parse::<usize>().unwrap();
            let start = Instant::now();
            for _ in 0..count {
                black_box(translate(black_box(&native)));
            }
            writeln!(stdout, "TIME\t{}", start.elapsed().as_nanos()).unwrap();
        }
        stdout.flush().unwrap();
    }
}
