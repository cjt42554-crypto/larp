//! Synthetic GFX10 programs through the production IR/lowering entry points.
use std::{env, fs, hint::black_box, path::PathBuf, time::Instant};

use crate::{
    dxbc, io, ir,
    native::{
        ComputeIo, HwStage, NativeProgram, ResourceType, RootParam, RootType, StageIo, UsedResource,
    },
    resource, structure,
};

fn store_words(words: &mut Vec<u32>, start: u16, stores: u16, source: u32) {
    words.push(0x7e00_0200 | source); // v_mov_b32 v0, source
    for store in 0..stores {
        let offset = 4 * (start + store);
        words.extend([0xe070_0000 | u32::from(offset), 0x8002_0000]); // store v0, s[8:11]
    }
}

fn shader(wave: u32, counted: bool, stores: u16) -> Vec<u8> {
    // s_mov_b32 s5, 0; s_load_dwordx4 s[8:11], s[4:5], 0
    let mut code = vec![0xbe85_0380, 0xf408_0202, 125 << 25];
    if counted {
        code.push(0xbe8c_0380); // s_mov_b32 s12, 0
        let start = code.len();
        store_words(&mut code, 0, stores, 12);
        code.push(0x800c_810c); // s_add_u32 s12, s12, 1
        code.push(0xbf0a_830c); // s_cmp_lt_u32 s12, 3
        let back = (start as isize - (code.len() + 1) as isize) as i16;
        code.push(0xbf85_0000 | u32::from(back as u16)); // s_cbranch_scc1
    } else {
        let mut a = Vec::new();
        let mut b = Vec::new();
        store_words(&mut a, 0, stores, 129);
        store_words(&mut b, stores, stores, 130);
        code.push(0xbf06_8000); // s_cmp_eq_u32 s0, 0
        code.push(0xbf84_0000 | (a.len() + 1) as u32); // s_cbranch_scc0
        code.extend(a);
        code.push(0xbf82_0000 | b.len() as u32); // s_branch
        code.extend(b);
    }
    code.push(0xbf81_0000);
    let native = NativeProgram {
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
    };
    let program = ir::build(&native.code, native.wave64, native.vgprs).unwrap();
    let structured = structure::structure(&program).unwrap();
    let resources =
        resource::track(&program, &native.layout, native.stage, Some(&structured)).unwrap();
    let shader_io = io::raise(&program, &native).unwrap();
    let container = dxbc::Container {
        digest: [0; 16],
        version: (0, 0),
        size: 0,
        parts: Vec::new(),
        raw: &[],
    };
    super::emit(
        &container,
        &native,
        &program,
        &structured,
        &shader_io,
        &resources,
    )
    .unwrap()
    .dxil
}

pub fn capture() {
    let case = env::var("HOIST_AUDIT_CASE").unwrap();
    let wave = env::var("HOIST_AUDIT_WAVE").unwrap().parse().unwrap();
    let path = PathBuf::from(env::var_os("HOIST_AUDIT_OUTPUT").unwrap());
    let repeats: usize = env::var("HOIST_AUDIT_REPEATS").unwrap().parse().unwrap();
    let (counted, stores) = match case.as_str() {
        "native-diamond" => (false, 1),
        "native-loop" => (true, 1),
        "native-tile8" => (false, 8),
        _ => panic!("unknown fixture {case}"),
    };
    let now = Instant::now();
    let bytes = shader(wave, counted, stores);
    let first = now.elapsed().as_nanos();
    let now = Instant::now();
    for _ in 0..repeats {
        black_box(shader(
            black_box(wave),
            black_box(counted),
            black_box(stores),
        ));
    }
    let warmed = now.elapsed().as_nanos();
    println!(
        "hoist_audit\t{case}\t{wave}\t{first}\t{repeats}\t{warmed}\t{}",
        bytes.len()
    );
    fs::write(path, bytes).unwrap();
}
