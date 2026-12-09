//! CPU-only public shader compiler probe for synthetic graphics and compute inputs.

use larp_shader::{dxbc, emit, io, ir, native, resource, structure};
use native::{ComputeIo, HwStage, NativeProgram, ResourceType, RootParam, RootType, StageIo, UsedResource};
use std::{env, fs, hint::black_box, io::{BufRead, Write}, path::Path, time::Instant};

fn render_target_signature() -> Vec<u8> {
    let mut signature: Vec<_> = [1_u32, 8, 0, 40, 0, 64, 3, 0]
        .into_iter()
        .flat_map(u32::to_le_bytes)
        .collect();
    signature.extend([15, 0, 0, 0, 0, 0, 0, 0]);
    signature.extend(b"SV_Target\0");
    signature
}

fn translate(code: Vec<u8>, compute: bool) -> Result<Vec<u8>, String> {
    let mut layout = vec![RootParam {
        root: RootType::Constants,
        table_offset_dwords: 0,
        sgprs: 4,
        base_register: 0,
        user_data: 0,
        slot: 0,
    }];
    let mut used = Vec::new();
    if compute {
        layout.push(RootParam {
            root: RootType::Table,
            table_offset_dwords: 0,
            sgprs: 1,
            base_register: 0,
            user_data: 4,
            slot: 1,
        });
        used.push(UsedResource {
            kind: ResourceType::Uav,
            root: RootType::Table,
            table_offset_dwords: 0,
            lower_bound: 0,
            stride: 0,
            dwords: 4,
            user_data: 4,
            slot: 1,
        });
    }
    let native = NativeProgram {
        stage: if compute { HwStage::Cs } else { HwStage::Ps },
        wave64: false,
        vgprs: 16,
        layout,
        used,
        io: if compute {
            StageIo::Cs(ComputeIo { rsrc2: 5 << 1, threads: [32, 1, 1] })
        } else {
            StageIo::Ps {
                inputs: Vec::new(),
                input_addr: 0,
                db_shader_control: 0,
                patches: Vec::new(),
            }
        },
        code,
    };
    let program = ir::build(&native.code, native.wave64, native.vgprs)
        .map_err(|e| format!("IR: {e}"))?;
    let structured = structure::structure(&program).map_err(|e| format!("structure: {e}"))?;
    let resources = resource::track(&program, &native.layout, native.stage, Some(&structured))
        .map_err(|e| format!("resources: {e}"))?;
    let shader_io = io::raise(&program, &native).map_err(|e| format!("I/O: {e}"))?;
    let signature = render_target_signature();
    let parts = if compute {
        Vec::new()
    } else {
        vec![dxbc::Part { fourcc: dxbc::FourCC::OSG1, offset: 0, data: &signature }]
    };
    let container = dxbc::Container {
        digest: [0; 16],
        version: (0, 0),
        size: 0,
        parts,
        raw: &[],
    };
    emit::emit(&container, &native, &program, &structured, &shader_io, &resources)
        .map(|shader| shader.dxil)
        .map_err(|e| format!("emission: {e}"))
}

fn main() {
    let args: Vec<_> = env::args().collect();
    let [_, case, profile, mask, output] = args.as_slice() else {
        panic!("expected CASE PROFILE MASK DXIL_OUTPUT");
    };
    let wave = if profile == "nvidia32" { 32 } else { 64 };
    emit::set_host_max_wave(wave);
    emit::set_host_nvidia(wave == 32);
    assert_eq!(emit::host_float_bits(), mask.parse::<u32>().unwrap());
    let guests = env::var_os("MED3_GRAPHICS_GUEST").unwrap();
    let guest = fs::read(Path::new(&guests).join(format!("{case}.gcn"))).unwrap();
    let compile = || translate(guest.clone(), false).unwrap();
    let expected = compile();
    fs::write(output, &expected).unwrap();
    for _ in 0..64 {
        assert_eq!(compile(), expected);
    }
    let mut stdout = std::io::stdout().lock();
    writeln!(stdout, "READY\t{}\t{}", expected.len(), guest.len()).unwrap();
    stdout.flush().unwrap();
    for line in std::io::stdin().lock().lines() {
        let command = line.unwrap();
        if command == "check" {
            assert_eq!(compile(), expected);
            writeln!(stdout, "IDENTICAL").unwrap();
        } else {
            let count = command.parse::<usize>().unwrap();
            let start = Instant::now();
            for _ in 0..count {
                black_box(compile());
            }
            writeln!(stdout, "TIME\t{}", start.elapsed().as_nanos()).unwrap();
        }
        stdout.flush().unwrap();
    }
}
