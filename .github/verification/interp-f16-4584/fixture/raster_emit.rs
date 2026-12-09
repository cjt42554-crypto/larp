use super::{Parts, SigElement, lower};
use crate::native::{HwStage, NativeProgram, PsInput, StageIo, Usage};
use crate::{io, ir, resource, structure};
use std::path::PathBuf;

fn pixel(high: bool, clamp: bool, omod: u32) -> Vec<u8> {
    assert!(omod <= 3);
    // Seed both halves of v3 with distinct values. The two VINTRP
    // passes read the perspective-center I and J inputs.
    let p2_lo = 0xD75A_0003 | (u32::from(high) << 14) | (u32::from(clamp) << 15);
    let p2_hi = 0x040A_0200 | (omod << 27);
    let words = [
        0x7E06_02FF, 0xBEEF_1234, // v_mov_b32 v3, 0xbeef1234
        0xD742_0002, 0x0002_0000, // v_interp_p1ll_f16 v2, v0, attr0.x
        p2_lo, p2_hi, // v_interp_p2_f16 v3, v1, attr0.x, v2
        0x3608_06FF, 0x0000_FFFF, // v_and_b32 v4, 0xffff, v3
        0x2C0A_0690, // v_lshrrev_b32 v5, 16, v3
        0x7E08_0D04, 0x7E0A_0D05, // v_cvt_f32_u32 v4, v4 ; v5, v5
        0xF800_180F, 0x0504_0504, // exp mrt0 v4, v5, v4, v5 done vm
        0xBF81_0000, // s_endpgm
    ];
    let native = NativeProgram {
        stage: HwStage::Ps,
        wave64: false,
        vgprs: 8,
        layout: Vec::new(),
        used: Vec::new(),
        io: StageIo::Ps {
            inputs: vec![PsInput { usage: Usage::Generic, row: 0, mask: 1, attr: 0,
                flat: false, fp16: true, pack2: false, row2: 0 }],
            input_addr: 1 << 1,
            db_shader_control: 0,
            patches: Vec::new(),
        },
        code: words.iter().flat_map(|w| w.to_le_bytes()).collect(),
    };
    let p = ir::build(&native.code, native.wave64, native.vgprs).expect("ir");
    let st = structure::structure(&p).expect("structure");
    let res = resource::track(&p, &native.layout, native.stage, Some(&st)).expect("resources");
    let io = io::raise(&p, &native).expect("stage IO");
    let element = |name: &str, kind, interp, usage| SigElement {
        name: name.into(), index: 0, kind, comp: 9, interp, row: Some(0),
        col: 0, cols: 4, usage, half: false,
    };
    lower(&Parts {
        native: &native, p: &p, st: &st, io: &io, res: &res,
        inputs: vec![element("TEXCOORD", 0, 2, 1)],
        outputs: vec![element("SV_Target", 16, 0, 15)],
        prims: Vec::new(), mesh_stride: 0,
    }).expect("lower").dxil
}

#[test]
#[ignore = "emit each raw pixel module for the standalone rasterization fixture"]
fn write_pixel_shaders_for_raster_readback() {
    let input = std::fs::read_to_string(std::env::var_os("INTERP_CASES").expect("case file")).unwrap();
    let output = PathBuf::from(std::env::var_os("INTERP_OUTPUT").expect("shader output directory"));
    for line in input.lines().skip(1) {
        let fields: Vec<_> = line.split('\t').collect();
        let [name, high, clamp, omod] = <[&str; 4]>::try_from(fields).unwrap();
        let dxil = pixel(high == "1", clamp == "1", omod.parse().unwrap());
        std::fs::write(output.join(format!("guest-{name}-raw.dxil")), dxil).unwrap();
    }
}
