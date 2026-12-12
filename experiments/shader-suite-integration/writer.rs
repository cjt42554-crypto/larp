// SPDX-License-Identifier: GPL-3.0-or-later
use super::*;

fn apply_probe_override(listed: bool) {
    use crate::emit::by_hash::{Lowering, set_test_lowering};
    set_test_lowering(Some(Lowering {
        rounded_points: listed,
        ..Lowering::default()
    }));
}

fn sampler(address: u32, truncation: bool, x_offset: Option<i32>, listed: bool) -> HostShader {
    apply_probe_override(listed);
    let mut code = vec![s_mov_b32(7, 0x80)];
    code.extend([0x3D << 26 | 0x03 << 18 | 12 << 6 | 6 >> 1, 3 << 25]);
    let sampler = [
        0x90 | address | u32::from(truncation) << 27,
        0,
        1 << 26,
        0x80,
    ];
    for (k, word) in sampler.into_iter().enumerate() {
        code.extend([s_mov_b32(20 + k as u8, 0xFF), word]);
    }
    let op = if let Some(offset) = x_offset {
        code.extend([
            vop1(1, 3, vgpr(2)),
            vop1(1, 2, vgpr(1)),
            vop1(1, 1, 255),
            offset as u32 & 63,
        ]);
        0x37 // image_sample_lz_o
    } else {
        0x27 // image_sample_lz
    };
    code.extend([0x3C << 26 | op << 18 | 0x108, 1 | 3 << 16 | 5 << 21]);
    let shader = build_cs_full(&code, true, [1, 1, 1], false, true, None, (|_| {}, |_| {}));
    assert_eq!(shader.samplers, [sampler]);
    shader
}

#[test]
#[ignore = "write synthetic containers under both translator profiles"]
fn compare_serializers() {
    let folder = std::path::PathBuf::from(std::env::var_os("EMIT_COMPARISON").unwrap());
    for (name, width, amd) in [("amd", 64, true), ("nvidia", 32, false)] {
        crate::emit::set_host_max_wave(width);
        crate::emit::set_host_amd(amd);
        crate::emit::set_host_nvidia(!amd);
        let export = |label: &str, mut shader: HostShader| {
            let stem = folder.join(format!("{name}-{label}"));
            std::fs::write(
                stem.with_extension("dxil"),
                std::mem::take(&mut shader.dxil),
            )
            .unwrap();
            std::fs::write(stem.with_extension("bindings"), format!("{shader:#?}\n")).unwrap();
        };
        for address in [0, 1, 2, 3, 6] {
            for offset in [None, Some(-8), Some(7)] {
                for truncation in [false, true] {
                    for listed in [false, true] {
                        let label = format!(
                            "point-{address}-{}-{}-{}",
                            offset.unwrap_or(0),
                            u8::from(truncation),
                            u8::from(listed)
                        );
                        export(&label, sampler(address, truncation, offset, listed));
                    }
                }
            }
        }
        apply_probe_override(false);
        let pair = |a, b| {
            [
                vop1(a, 3, 257),
                vop1(b, 4, 258),
                host_float_tests::vop2(7, 0, 4, 259),
            ]
        };
        for (key, a, b) in [("ss", 5, 5), ("su", 5, 6), ("us", 6, 5), ("uu", 6, 6)] {
            export(key, build_valu_cs(&pair(a, b)));
        }
        for depth in [1, 16, 64, 256] {
            let mut body: Vec<_> = (0..depth)
                .map(|i| host_float_tests::vop2(7, 1, 2 + (i % 2) as u8, 257))
                .collect();
            body.push(vop1(1, 0, 257));
            export(&format!("chain-{depth}"), build_valu_cs(&body));
        }
    }
}
