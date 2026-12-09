// SPDX-License-Identifier: GPL-3.0-or-later
//! Local readback of valid VOP3 i32/u32 median programs through the production emitter.

use std::fmt::Write as _;
use std::path::Path;

use super::*;

const SEED: u32 = 4501;
const EDGES: [u32; 24] = [
    0,
    1,
    2,
    11,
    63,
    64,
    65,
    0xff,
    0x100,
    0x7fff,
    0x8000,
    0xffff,
    0x1_0000,
    0xff_ffff,
    0x100_0000,
    0x7fff_fffd,
    0x7fff_fffe,
    0x7fff_ffff,
    0x8000_0000,
    0x8000_0001,
    0x8000_0002,
    0xffff_fffd,
    0xffff_fffe,
    0xffff_ffff,
];

struct Shape {
    name: String,
    constants: [Option<u32>; 3],
    all_from_moves: bool,
}

fn push_shape(shapes: &mut Vec<Shape>, name: impl Into<String>, constants: [Option<u32>; 3]) {
    shapes.push(Shape {
        name: name.into(),
        constants,
        all_from_moves: false,
    });
}

fn shapes(signed: bool) -> Vec<Shape> {
    let (minimum, maximum) = if signed {
        (0x8000_0000, 0x7fff_ffff)
    } else {
        (0, 0xffff_ffff)
    };
    let mid = 0x0001_0001;
    let mut result = Vec::new();
    push_shape(&mut result, "registers", [None; 3]);
    push_shape(&mut result, "one-interior-literal", [None, Some(mid), None]);
    for i in 0..3 {
        for (bound, value) in [("floor", minimum), ("ceiling", maximum)] {
            let mut constants = [None; 3];
            constants[i] = Some(value);
            push_shape(&mut result, format!("one-{bound}-slot{i}"), constants);
        }
    }
    for (label, a, b) in [
        ("full-domain", minimum, maximum),
        ("sign-bit", 0x7fff_ffff, 0x8000_0000),
    ] {
        for value_slot in 0..3 {
            for reverse in [false, true] {
                let mut constants = [None; 3];
                let [first, second] = if reverse { [b, a] } else { [a, b] };
                let mut constants_by_slot = [Some(first), Some(second)].into_iter();
                for (i, at) in constants.iter_mut().enumerate() {
                    if i != value_slot {
                        *at = constants_by_slot.next().unwrap();
                    }
                }
                push_shape(
                    &mut result,
                    format!("{label}-value{value_slot}-order{}", u8::from(reverse)),
                    constants,
                );
            }
        }
    }
    for (label, a, b) in [
        ("boundary8", 0xff, 0x100),
        ("boundary16", 0xffff, 0x1_0000),
        ("boundary24", 0xff_ffff, 0x100_0000),
        ("equal-wide", 0x8000_0001, 0x8000_0001),
        ("next-to-ceiling-u32", 0xffff_fffe, 0xffff_ffff),
        ("floor-and-mid", minimum, mid),
        ("ceiling-and-mid", maximum, mid),
    ] {
        push_shape(&mut result, label, [Some(a), None, Some(b)]);
    }
    result.push(Shape {
        name: "both-from-moves".into(),
        constants: [Some(0x8000_0002), Some(0x4000_0000), None],
        all_from_moves: true,
    });
    for (label, values) in [
        (
            "all-constant-sign-cross",
            [0xffff_fffe, 0x8000_0001, 0x7fff_ffff],
        ),
        (
            "all-constant-sign-ties",
            [0x8000_0000, 0x7fff_ffff, 0x8000_0000],
        ),
        ("all-constant-extremes", [maximum, minimum, mid]),
    ] {
        push_shape(&mut result, label, values.map(Some));
    }
    result
}

fn encode(signed: bool, shape: &Shape) -> Vec<u32> {
    let last = shape.constants.iter().rposition(Option::is_some);
    let mut sources = [vgpr(1), vgpr(2), vgpr(3)];
    let mut body = Vec::new();
    let mut vop3_literal = None;
    for (slot, value) in shape.constants.into_iter().enumerate() {
        let Some(value) = value else { continue };
        if !shape.all_from_moves && Some(slot) == last {
            sources[slot] = 255;
            vop3_literal = Some(value);
        } else {
            // A legal VOP1 literal followed by its own dword. VOP3 takes at most one literal.
            let dst = 5 + slot as u8;
            body.extend([vop1(0x001, dst, 255), value]);
            sources[slot] = vgpr(dst);
        }
    }
    let [a, b, c] = sources.map(u32::from);
    let opcode = if signed { 0x158 } else { 0x159 };
    body.extend([0x35 << 26 | opcode << 16, a | b << 9 | c << 18]);
    body.extend(vop3_literal);
    body
}

fn values() -> Vec<[u32; 4]> {
    let mut result = Vec::new();
    for (i, &x) in EDGES.iter().enumerate() {
        let y = EDGES[(i + 1) % EDGES.len()];
        let z = EDGES[(i + EDGES.len() / 2) % EDGES.len()];
        result.push([x, y, z, 0]);
        result.push([x, z, x, 0]);
    }
    let mut state = SEED;
    for _ in 0..32 {
        let mut next = || {
            state ^= state << 13;
            state ^= state >> 17;
            state ^= state << 5;
            state
        };
        result.push([next(), next(), next(), 0]);
    }
    result
}

fn reference(signed: bool, shape: &Shape, input: [u32; 4]) -> u32 {
    let mut words = std::array::from_fn::<_, 3, _>(|i| shape.constants[i].unwrap_or(input[i]));
    if signed {
        let mut values = words.map(|word| word as i32);
        values.sort_unstable();
        values[1] as u32
    } else {
        words.sort_unstable();
        words[1]
    }
}

fn check_device(host: &Host) {
    let expected_vendor =
        u32::from_str_radix(&std::env::var("INT_MEDIAN_VENDOR").unwrap(), 16).unwrap();
    let mut waves = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
    // SAFETY: standard identity and capability queries for the live D3D12 device.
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
    let len = desc
        .Description
        .iter()
        .position(|&c| c == 0)
        .unwrap_or(desc.Description.len());
    println!(
        "DEVICE {:04x}:{:04x} flags={:#x} wave_min={} wave_max={} {}",
        desc.VendorId,
        desc.DeviceId,
        desc.Flags,
        waves.WaveLaneCountMin,
        waves.WaveLaneCountMax,
        String::from_utf16_lossy(&desc.Description[..len])
    );
    assert_eq!(desc.VendorId, expected_vendor);
    assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
}

#[test]
#[ignore = "local matrix and D3D12 readback fixture"]
fn probe_median_matrix() {
    let out = std::env::var_os("INT_MEDIAN_OUTPUT").expect("INT_MEDIAN_OUTPUT");
    let out = Path::new(&out);
    let gpu = match std::env::var("INT_MEDIAN_MODE").as_deref() {
        Ok("emit") => None,
        Ok("matrix") => {
            let host = device(false).expect("D3D12 hardware SM 6.6 device");
            check_device(&host);
            Some(host)
        }
        mode => panic!("unknown probe mode {mode:?}"),
    };
    let shaders = out.join("dxil");
    std::fs::create_dir_all(&shaders).unwrap();
    let cases = values();
    let mut data = String::from("shader\tcase\ta\tb\tc\texpected\tactual\n");
    let mut program_count = 0;
    for signed in [false, true] {
        let kind = if signed { "i32" } else { "u32" };
        for wave64 in [false, true] {
            let wave = if wave64 { 64 } else { 32 };
            for shape in shapes(signed) {
                let byte_words = encode(signed, &shape);
                let shader = build_cs_with(&byte_words, false, [1, 1, 1], wave64, true);
                let name = format!("{kind}-guest{wave}-{}", shape.name);
                std::fs::write(shaders.join(format!("{name}.dxil")), &shader.dxil).unwrap();
                program_count += 1;
                if let Some(host) = &gpu {
                    let readback =
                        run(host, &shader, &cases, None).unwrap_or_else(|e| panic!("{name}: {e}"));
                    assert_eq!(readback.len(), cases.len());
                    for (i, (&raw, actual)) in cases.iter().zip(readback).enumerate() {
                        let expected = reference(signed, &shape, raw);
                        let [a, b, c] = std::array::from_fn::<_, 3, _>(|slot| {
                            shape.constants[slot].unwrap_or(raw[slot])
                        });
                        writeln!(
                            data,
                            "{name}\t{i}\t{a:08x}\t{b:08x}\t{c:08x}\t{expected:08x}\t{actual:08x}"
                        )
                        .unwrap();
                        assert_eq!(
                            actual, expected,
                            "{name} case={i} operands=[{a:#010x},{b:#010x},{c:#010x}]"
                        );
                    }
                }
            }
        }
    }
    if gpu.is_some() {
        std::fs::write(out.join("readback.tsv"), data).unwrap();
        println!(
            "CHECK shaders={program_count} cases_per_shader={} readbacks={} seed={SEED}",
            cases.len(),
            cases.len() * program_count
        );
    } else {
        println!(
            "EMIT shaders={program_count} cases_per_shader={} seed={SEED}",
            cases.len()
        );
    }
}
