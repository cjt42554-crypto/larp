// SPDX-License-Identifier: GPL-3.0-or-later
use super::*;
use larp_shader::native::{ComputeIo, StageIo};
use larp_shader::{RootParam, UsedResource};
use std::fmt::Write;

const FORMULA: &str = "0aa7934094794dbf";
const WATER: [&str; 2] = ["6871d6e4b3ac9a10", "926c46bab3b86bd6"];

fn table_layout() -> NativeProgram {
    NativeProgram {
        stage: HwStage::Cs,
        wave64: true,
        vgprs: 2,
        layout: (0..2u8)
            .map(|slot| RootParam {
                root: RootType::Table,
                table_offset_dwords: 0,
                sgprs: 1,
                base_register: 0,
                user_data: slot,
                slot,
            })
            .collect(),
        used: (0..2u8)
            .map(|slot| UsedResource {
                kind: ResourceType::Srv,
                root: RootType::Table,
                table_offset_dwords: 0,
                lower_bound: 0,
                stride: 0,
                dwords: 8,
                user_data: slot,
                slot,
            })
            .collect(),
        io: StageIo::Cs(ComputeIo {
            rsrc2: 4 << 1,
            threads: [8, 8, 1],
        }),
        // Valid S_ENDPGM. Only the declared layout is read by this loader fixture.
        code: 0xbf81_0000u32.to_le_bytes().to_vec(),
    }
}

fn translated_formula(ordinary: &[u8]) -> HostShader {
    HostShader {
        stage: HwStage::Cs,
        dxil: ordinary.to_vec(),
        samplers: vec![],
        static_samplers: vec![],
        user_data: (0..4)
            .map(|i| UserData {
                index: i,
                slot: 0,
                root: RootType::Constants,
                dword: i,
            })
            .chain([
                UserData {
                    index: 4,
                    slot: 1,
                    root: RootType::Table,
                    dword: 0,
                },
                UserData {
                    index: 5,
                    slot: 0,
                    root: RootType::Other(USER_GROUP_BASE),
                    dword: 0,
                },
            ])
            .collect(),
        root_cbvs: vec![],
        root_srvs: vec![SLOT_TABLES, SLOT_SHIFTS],
        root_uavs: vec![],
        root_indexed_views: vec![],
        half_views: vec![],
        half_accesses: 0,
        lds_meetings: [0; 2],
        constant_reads: vec![],
        slot_views: vec![],
    }
}

#[test]
#[ignore = "uses a prepared replacement folder in a fresh process"]
fn load_formula_and_surface_interfaces() {
    let get = |s| std::env::var(s).unwrap();
    let package = get("LOADER_PACKAGE");
    let wide = get("LOADER_WIDE") == "1";
    let nvidia = get("LOADER_NVIDIA") == "1";
    let disabled = matches!(package.as_str(), "off" | "formula-off");
    assert!(["full", "no-sidecars", "349-sidecar", "formula-on", "formula-off", "off"].contains(&package.as_str()));
    larp_shader::emit::set_view_heap_limit(if wide { 2_097_151 } else { 999_999 });
    larp_shader::emit::set_host_nvidia(nvidia);
    open().expect("valid compiled replacement package");

    let original = std::fs::read(get("LOADER_ORIGINAL")).unwrap();
    let native = table_layout();
    let mut f = translated_formula(&original);
    let dir = PathBuf::from(get("LOADER_DIRECTORY"));
    let chosen = if wide { dir.join("heap-2097152") } else { dir };
    let mut text = String::new();
    let result = apply(FORMULA, "compute", &mut f);
    assert_eq!(result.is_some(), !disabled);
    if disabled {
        assert_eq!(f.dxil, original);
    } else {
        let path = chosen.join(format!("{FORMULA}.compute.dxil"));
        assert_eq!(result.unwrap(), path);
        assert_eq!(f.dxil, std::fs::read(path).unwrap());
    }
    assert!(without_translation(FORMULA, "compute", &native).is_none());
    writeln!(
        text,
        "{package}\t{wide}\t{nvidia}\t{FORMULA}\t{}\tfalse\t0\t{}",
        result.is_some(),
        blake3::hash(&f.dxil)
    )
    .unwrap();
    for hash in WATER {
        let expect = matches!(package.as_str(), "full" | "formula-on" | "formula-off")
            || (package == "349-sidecar" && hash == WATER[1]);
        let fallback = without_translation(hash, "compute", &native);
        assert_eq!(fallback.is_some(), expect, "{hash} fallback");
        if let Some(mut water) = fallback {
            let sampler_count = water.static_samplers.len();
            assert_eq!(sampler_count, 6);
            let comparisons: Vec<_> = water
                .static_samplers
                .iter()
                .map(|sampler| sampler.filter & 0x80 != 0)
                .collect();
            assert_eq!(comparisons, [false, false, false, false, true, false]);
            assert!(water.root_srvs.contains(&SLOT_TABLES) && water.root_srvs.contains(&SLOT_SHIFTS));
            let file = apply(hash, "compute", &mut water).expect("select the verified replacement");
            assert_eq!(file, chosen.join(format!("{hash}.compute.dxil")));
            assert_eq!(water.dxil, std::fs::read(file).unwrap());
            writeln!(
                text,
                "{package}\t{wide}\t{nvidia}\t{hash}\ttrue\ttrue\t{sampler_count}\t{}",
                blake3::hash(&water.dxil)
            )
            .unwrap();
        } else {
            writeln!(text, "{package}\t{wide}\t{nvidia}\t{hash}\tfalse\tfalse\t0\t-").unwrap();
        }
    }
    std::fs::write(get("LOADER_OUTPUT"), text).unwrap();
}
