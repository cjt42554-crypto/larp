use super::*;
use std::collections::BTreeMap;
use std::fmt::Write as _;
use std::path::PathBuf;

struct Case<'a> {
    group: &'a str,
    label: &'a str,
    input: [u32; 4],
}

fn read_hex(value: &str) -> u32 {
    u32::from_str_radix(value, 16).unwrap()
}

fn adapter(host: &Host, warp: bool) -> D3D12_FEATURE_DATA_D3D12_OPTIONS1 {
    let mut waves = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
    // SAFETY: fixed feature buffer and valid DXGI calls on an alive device.
    let desc = unsafe {
        host.device
            .CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS1,
                (&raw mut waves).cast(),
                size_of_val(&waves) as u32,
            )
            .unwrap();
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory
            .EnumAdapterByLuid(host.device.GetAdapterLuid())
            .unwrap();
        adapter.GetDesc1().unwrap()
    };
    if warp {
        assert_eq!((desc.VendorId, desc.DeviceId), (0x1414, 0x008c));
    } else {
        assert_eq!(
            desc.VendorId,
            read_hex(&std::env::var("PRODUCTION_F32_VENDOR").unwrap())
        );
    }
    assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32 != 0, warp);
    println!(
        "ADAPTER {:04x}:{:04x} FLAGS {:#x} WAVES {}..={}",
        desc.VendorId, desc.DeviceId, desc.Flags, waves.WaveLaneCountMin, waves.WaveLaneCountMax
    );
    waves
}

/// Invoke the same paired-lane compiler helper used by the hash-directed
/// production form, using a synthetic group of 64 lanes.
fn build_paired(body: &[u32]) -> HostShader {
    let mut words = vec![s_mov_b32(5, 0x80)];
    words.extend_from_slice(&s_load_dwordx4(8, 4));
    for i in 0..4 {
        words.push(vop1(0x001, i + 1, sgpr(i)));
    }
    words.extend_from_slice(body);
    words.push(S_ENDPGM);
    let native = NativeProgram {
        stage: HwStage::Cs,
        wave64: true,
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
            threads: [64, 1, 1],
        }),
        code: words.iter().flat_map(|word| word.to_le_bytes()).collect(),
    };
    let program = ir::build(&native.code, native.wave64, native.vgprs).expect("ir::build");
    let container = crate::dxbc::Container {
        digest: [0; 16],
        version: (0, 0),
        size: 0,
        parts: Vec::new(),
        raw: &[],
    };
    let (shader, wave) = super::super::super::lane_pairs(&container, &native, &program)
        .expect("production lane-pairs emitter");
    assert_eq!(wave, Some(32));
    shader
}

fn record(output: &mut String, path: &str, wave: u32, case: &Case<'_>, lane: usize, got: u32) {
    let [mut a, mut b, mut c, _] = case.input;
    if path == "fma_neg" || (path == "lane_pairs" && lane >= 32) {
        a ^= 0x8000_0000;
        c ^= 0x8000_0000;
    }
    if path == "fmamk" {
        b = 0x3f80_0001;
    }
    if path == "fmaak" {
        c = 0xbf80_0002;
    }
    writeln!(
        output,
        "{path}\t{wave}\t{}\t{}\t{lane}\t{a:08x}\t{b:08x}\t{c:08x}\t{got:08x}",
        case.group, case.label,
    )
    .unwrap();
}

#[test]
#[ignore = "local synthetic F32 production-emitter hardware readback"]
fn readback_f32_production() {
    let root = PathBuf::from(std::env::var_os("PRODUCTION_F32_DIR").expect("fixture directory"));
    let output = PathBuf::from(std::env::var_os("PRODUCTION_F32_OUT").expect("output directory"));
    std::fs::create_dir_all(&output).unwrap();
    let dxil = output.join("dxil");
    std::fs::create_dir_all(&dxil).unwrap();

    let instructions = std::fs::read_to_string(root.join("ops.tsv")).unwrap();
    let bodies: BTreeMap<_, Vec<_>> = instructions
        .lines()
        .map(|line| {
            let mut parts = line.split_whitespace();
            (parts.next().unwrap(), parts.map(read_hex).collect())
        })
        .collect();
    let data = std::fs::read_to_string(root.join("cases.tsv")).unwrap();
    let cases: Vec<_> = data
        .lines()
        .skip(1)
        .map(|row| {
            let mut fields = row.split_whitespace();
            let group = fields.next().unwrap();
            let label = fields.next().unwrap();
            let input = std::array::from_fn(|i| {
                if i == 3 {
                    0
                } else {
                    read_hex(fields.next().unwrap())
                }
            });
            assert!(fields.next().is_none());
            Case {
                group,
                label,
                input,
            }
        })
        .collect();

    let warp = std::env::var_os("PRODUCTION_F32_WARP").is_some_and(|flag| flag == "1");
    let emit_only = std::env::var_os("PRODUCTION_F32_EMIT_ONLY").is_some_and(|flag| flag == "1");
    let host = if emit_only {
        None
    } else {
        Some(device(warp).expect("SM 6.6 compute adapter"))
    };
    let waves = host.as_ref().map(|host| adapter(host, warp));
    let inputs: Vec<_> = cases.iter().map(|case| case.input).collect();
    let mut rows = String::from("path\twave\tgroup\tcase\tlane\ta\tb\tc\treadback\n");
    for (name, body) in &bodies {
        if *name == "lane_pairs" {
            continue;
        }
        for wave in [32, 64] {
            let shader = build_cs_with(body, false, [1, 1, 1], wave == 64, true);
            std::fs::write(dxil.join(format!("{name}-{wave}.dxil")), &shader.dxil).unwrap();
            if let Some(host) = &host {
                let observed = run(host, &shader, &inputs, None).expect("compute readback");
                assert_eq!(observed.len(), inputs.len());
                for (case, got) in cases.iter().zip(observed) {
                    record(&mut rows, name, wave, case, 0, got);
                }
            }
            println!("DONE {name} wave{wave}");
        }
    }
    if !emit_only {
        std::fs::write(output.join("readback.tsv"), &rows).unwrap();
    }

    if !warp {
        let cases: Vec<_> = cases
            .iter()
            .filter(|case| {
                matches!(
                    case.label,
                    "positive-cancellation"
                        | "negative-cancellation"
                        | "finite-exact"
                        | "zero-80000000-40000000-80000000-slot0"
                        | "positive-overflow-cancel"
                )
            })
            .collect();
        let shader = build_paired(&bodies["lane_pairs"]);
        std::fs::write(dxil.join("lane_pairs-64.dxil"), &shader.dxil).unwrap();
        if let Some(host) = &host {
            let waves = waves.unwrap();
            assert!((waves.WaveLaneCountMin..=waves.WaveLaneCountMax).contains(&32));
            let inputs: Vec<_> = cases.iter().map(|case| case.input).collect();
            let observed = run_words(host, &shader, &inputs, None, 64).expect("paired readback");
            assert_eq!(observed.len(), 64 * inputs.len());
            for (case, wave) in cases.into_iter().zip(observed.chunks_exact(64)) {
                for (lane, &got) in wave.iter().enumerate() {
                    record(&mut rows, "lane_pairs", 64, case, lane, got);
                }
            }
            std::fs::write(output.join("readback.tsv"), &rows).unwrap();
        }
    }
}
