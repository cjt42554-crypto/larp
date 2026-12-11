// SPDX-License-Identifier: GPL-3.0-or-later
// The guest DPP, permlanex16 and readlane sequence and the first mask cases
// follow EdouardSence's public #4633 test (discussion comment 7584358160).
use super::*;
use std::path::{Path, PathBuf};

const SENTINEL: u32 = 0x55aa_5aa5;
const WIDTH: usize = 64;
const PARTIAL_REFUSAL: &str = "a wave sum of 16-bit floats where not every lane runs";

#[derive(Clone, Copy, Debug)]
enum Pattern {
    Mixed,
    CancelPairs,
}

impl Pattern {
    fn label(self) -> &'static str {
        match self {
            Self::Mixed => "mixed",
            Self::CancelPairs => "pairs",
        }
    }

    fn term(self, lane: u32, a: u32, b: u32) -> u16 {
        let index = match self {
            Self::Mixed => lane,
            Self::CancelPairs => lane >> 1,
        };
        let x = index.wrapping_mul(a).wrapping_add(b);
        let sign = match self {
            Self::Mixed => (x & 0x2000) << 2,
            Self::CancelPairs => (lane & 1) << 15,
        };
        (((x & 0x1fff) + 0x2000) | sign) as u16
    }
}

const PATTERNS: [Pattern; 2] = [Pattern::Mixed, Pattern::CancelPairs];
const PARAMETERS: [(u32, u32); 6] = [
    (37, 11), (1021, 4093), (731, 17_101), (4095, 1), (0, 8192 + 11), (8191, 0x1f10),
];
const MASKS: [u64; 24] = [
    u64::MAX, 0, 1, 1 << 31, 1 << 32, 1 << 63, (1 << 33) - 1, 0xffff,
    0xaaaa_aaaa_aaaa_aaaa, 0x0000_0001_5555_5555, 0x0001_0000_8000_0001,
    0xf0f0_f0f0_0000_0000, 0x9abc_def0_1234_5678, 0x7fff_ffff_ffff_fffe,
    (1 << 31) | (1 << 32), 0x0000_0000_ffff_ffff, 0xffff_ffff_0000_0000,
    0x0002_0020_0000_0000, 0xc000_0000_0000_0003, 0x4242_4242_2424_2424,
    0x81e0_937d_1856_a415, 0x3c24_5bff_e98c_5aa8, 0x71d7_18ab_35d7_40df,
    0x9186_2a55_8ca1_6004,
];

// VOP2, VOPC, VOP3 and SOP1 encodings matching the public fixture.
const fn vop2(op: u8, dst: u8, rhs: u8, lhs: u16) -> u32 {
    (op as u32) << 25 | (dst as u32) << 17 | (rhs as u32) << 9 | lhs as u32
}

const fn vopc(op: u8, rhs: u8, lhs: u16) -> u32 {
    0x3e << 25 | (op as u32) << 17 | (rhs as u32) << 9 | lhs as u32
}

const fn vop3(op: u16, dst: u8, a: u16, b: u16, c: u16) -> [u32; 2] {
    [0x35 << 26 | (op as u32) << 16 | dst as u32, (c as u32) << 18 | (b as u32) << 9 | a as u32]
}

const fn sop1(op: u8, dst: u8, src: u8) -> u32 {
    0xbe80_0000 | (dst as u32) << 16 | (op as u32) << 8 | src as u32
}

const fn add_dpp(dst: u8, src: u8, ctrl: u16) -> [u32; 2] {
    [vop2(0x32, dst, src, 250), 0xff00_0000 | (ctrl as u32) << 8 | src as u32]
}

const fn store_at_lane(value: u8, byte_offset: u8) -> [u32; 2] {
    [0xe070_1000, 0x8002_0000 | (value as u32) << 8 | byte_offset as u32]
}

fn guest_words(pattern: Pattern, masked: bool, scalar_escape: bool) -> Vec<u32> {
    const LITERAL: u16 = 255;
    let mut words = vec![s_mov_b32(5, 0x80)];
    words.extend(s_load_dwordx4(8, 4));
    words.extend((0..4u8).map(|i| vop1(0x001, i + 1, sgpr(i))));
    words.push(vop2(0x1a, 8, 0, 128 + 2)); // v8 = 4 * dispatch lane ID
    let index = match pattern {
        Pattern::Mixed => 0,
        Pattern::CancelPairs => {
            words.push(vop2(0x16, 5, 0, 128 + 1)); // v5 = floor(lane / 2)
            5
        }
    };
    words.extend([vop2(0x0b, 5, index, vgpr(3)), vop2(0x25, 5, 5, vgpr(4))]);
    match pattern {
        Pattern::Mixed => words.extend([
            vop2(0x1b, 7, 5, LITERAL), 0x2000, vop2(0x1a, 7, 7, 128 + 2),
        ]),
        Pattern::CancelPairs => words.extend([
            vop2(0x1b, 7, 0, 128 + 1), vop2(0x1a, 7, 7, 128 + 15),
        ]),
    }
    words.extend([
        vop2(0x1b, 5, 5, LITERAL), 0x1fff, vop2(0x25, 5, 5, LITERAL), 0x2000,
        vop2(0x1c, 5, 5, vgpr(7)), // v_or_b32 v5, v7, v5: merge sign with half magnitude
    ]);

    let mut region = Vec::new();
    if scalar_escape {
        words.push(s_mov_b32(18, 128));
        region.push(s_mov_b32(18, 129));
    }
    region.push(sop1(0x25, 14, 193)); // s_or_saveexec_b64 s[14:15], -1
    region.extend(vop3(0x101, 6, 128, vgpr(5), 14));
    region.extend(add_dpp(7, 6, 0xb1)); // quad_perm:[1,0,3,2]
    region.extend(add_dpp(6, 7, 0x4e)); // quad_perm:[2,3,0,1]
    region.extend(add_dpp(7, 6, 0x164)); // row_xmask:4
    region.extend(add_dpp(6, 7, 0x168)); // row_xmask:8
    region.extend(vop3(0x378, 7, vgpr(6), 128, 128)); // permlanex16
    region.push(vop2(0x32, 1, 6, vgpr(7)));
    region.extend(vop3(0x360, 16, vgpr(1), 128, 0)); // readlane 0
    region.extend(vop3(0x360, 17, vgpr(1), 128 + 32, 0)); // readlane 32
    region.push(vop1(0x001, 2, sgpr(17)));
    region.push(vop2(0x32, 0, 2, sgpr(16)));
    region.push(sop1(0x04, 126, 14)); // restore EXEC to the region mask
    region.extend([vop2(0x1b, 0, 0, LITERAL), 0xffff]);
    region.extend(store_at_lane(0, 8));

    if masked {
        words.extend([
            vop2(0x1b, 7, 0, 128 + 31), vopc(0xc4, 0, 128 + 32),
            vop2(0x01, 6, 1, vgpr(2)), vop2(0x16, 6, 6, vgpr(7)),
            vop2(0x1b, 6, 6, 128 + 1), vopc(0xc5, 6, 128),
            s_and_saveexec_vcc64(12), s_cbranch_execz(region.len() as u32),
        ]);
    }
    words.extend(region);
    if masked {
        words.push(s_or_exec64(12));
    }
    if scalar_escape {
        // Keep the scalar written in the masked region live at the join.
        // The compile-only workgroup has 128 unique lanes. Its flag would
        // occupy a separate 512-byte result plane if executed.
        words.push(vop1(0x001, 0, sgpr(18)));
        let [first, second] = store_at_lane(0, 8);
        words.extend([first | 512, second]);
    }
    words.push(S_ENDPGM);
    words
}

// Exact binary16 values are integral multiples of 2^-24. Perform the
// entire addition on that grid, then round once to precision 11, ties even.
fn half_units(h: u16) -> i64 {
    let exponent = u32::from((h >> 10) & 31);
    let fraction = i64::from(h & 1023);
    let units = if exponent == 0 { fraction } else { (1024 + fraction) << (exponent - 1) };
    if h & 0x8000 == 0 { units } else { -units }
}

fn add_half(a: u16, b: u16) -> u16 {
    let sum = half_units(a) + half_units(b);
    if sum == 0 {
        return if a == 0x8000 && b == 0x8000 { 0x8000 } else { 0 };
    }
    let mag = sum.unsigned_abs();
    let sign = if sum < 0 { 0x8000 } else { 0 };
    if mag < 1024 {
        return sign | mag as u16;
    }
    let shift = mag.ilog2() - 10;
    let sig = mag >> shift;
    let rounded = if shift == 0 {
        sig
    } else {
        let rest = mag - (sig << shift);
        let tie = 1u64 << (shift - 1);
        sig + u64::from(rest > tie || (rest == tie && sig & 1 != 0))
    };
    let payload = ((shift + 1) << 10) + (rounded as u32 - 1024);
    assert!(payload < 0x7c00, "controlled fixture overflowed binary16");
    sign | payload as u16
}

fn expected(pattern: Pattern, mask: u64, a: u32, b: u32) -> u16 {
    let mut terms = [0; WIDTH];
    for (lane, term) in terms.iter_mut().enumerate() {
        if mask & (1 << lane) != 0 {
            *term = pattern.term(lane as u32, a, b);
        }
    }
    for step in [1, 2, 4, 8, 16, 32] {
        for base in (0..WIDTH).step_by(step * 2) {
            terms[base] = add_half(terms[base], terms[base + step]);
        }
    }
    terms[0]
}

fn translate(pattern: Pattern, masked: bool, threads: u32, host_wave: u32, retry: bool) -> Result<HostShader, String> {
    let code = guest_words(pattern, masked, threads == 128).iter().flat_map(|w| w.to_le_bytes()).collect();
    let native = NativeProgram {
        stage: HwStage::Cs, wave64: true, vgprs: 9, code,
        layout: vec![
            RootParam { root: RootType::Constants, table_offset_dwords: 0, sgprs: 4, base_register: 0, user_data: 0, slot: 0 },
            RootParam { root: RootType::Table, table_offset_dwords: 0, sgprs: 1, base_register: 0, user_data: 4, slot: 1 },
        ],
        used: vec![UsedResource {
            kind: ResourceType::Uav, root: RootType::Table, table_offset_dwords: 0, lower_bound: 0,
            stride: 0, dwords: 4, user_data: 4, slot: 1,
        }],
        io: StageIo::Cs(ComputeIo { rsrc2: 5 << 1, threads: [threads, 1, 1] }),
    };
    let ir = ir::build(&native.code, native.wave64, native.vgprs).expect("guest IR");
    let st = structure::structure(&ir).expect("guest CFG");
    let res = resource::track(&ir, &native.layout, native.stage, Some(&st)).expect("resources");
    let io = io::raise(&ir, &native).expect("guest inputs");
    let container = crate::dxbc::Container { digest: [0; 16], version: (0, 0), size: 0, parts: Vec::new(), raw: &[] };
    let prev = lower::TEST_HOST_WAVE32.replace(Some(host_wave == 32));
    lower::take_needs();
    let result = if retry {
        super::super::super::emit(&container, &native, &ir, &st, &io, &res)
    } else {
        super::super::super::emit_program(&container, &native, &ir, &st, &io, &res).map(|(shader, _)| shader)
    };
    lower::take_needs();
    lower::TEST_HOST_WAVE32.set(prev);
    result.map_err(|e| format!("{e:?}"))
}

fn output_dir() -> PathBuf {
    let out = PathBuf::from(std::env::var_os("REDUCE_OUT").expect("REDUCE_OUT"));
    std::fs::create_dir_all(&out).unwrap();
    out
}

fn save(out: &Path, name: &str, bytes: &[u8]) {
    std::fs::write(out.join(name), bytes).unwrap();
}

#[test]
fn compile_matrix() {
    let out = output_dir();
    for wave in [32, 64] {
        for pattern in PATTERNS {
            for (threads, masked) in [(64, false), (64, true), (48, false), (128, true)] {
                let mode = if masked { "masked" } else { "full" };
                let words = guest_words(pattern, masked, threads == 128);
                let assembly = words.iter().map(|word| format!("{word:08x}\n")).collect::<String>();
                save(&out, &format!("{}-{mode}-group{threads}.dwords.txt", pattern.label()), assembly.as_bytes());
                for retry in [false, true] {
                    let stage = if retry { "final" } else { "original" };
                    let name = format!("{}-wave{wave}-{mode}-group{threads}-{stage}", pattern.label());
                    match translate(pattern, masked, threads, wave, retry) {
                        Ok(shader) => {
                            println!("REDUCE_COMPILE\t{name}\tsupported\t{}", shader.dxil.len());
                            save(&out, &format!("{name}.dxil"), &shader.dxil);
                        }
                        Err(error) => {
                            assert!(error.contains(PARTIAL_REFUSAL)
                                || error.contains("is not full"), "{name}: {error}");
                            println!("REDUCE_COMPILE\t{name}\trefused\t{error}");
                        }
                    }
                }
            }
        }
    }
}

#[test]
fn physical_outputs() {
    let profile = std::env::var("REDUCE_PCI").expect("REDUCE_PCI=vendor:device");
    let host_wave: u32 = std::env::var("REDUCE_WAVE").expect("REDUCE_WAVE").parse().unwrap();
    assert!(matches!(host_wave, 32 | 64));
    let masked = std::env::var("REDUCE_MODE").as_deref() == Ok("masked");
    let host = device(false).expect("physical D3D12 adapter");
    let _locked = super::super::super::host::GPU_TEST_LOCK.lock().unwrap();
    // SAFETY: feature query and adapter lookup on the live D3D12 device.
    let (description, caps) = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
        let mut caps = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
        host.device.CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS1, (&raw mut caps).cast(), size_of_val(&caps) as u32).unwrap();
        (adapter.GetDesc1().unwrap(), caps)
    };
    assert_eq!(format!("{:04x}:{:04x}", description.VendorId, description.DeviceId), profile);
    assert_eq!(description.Flags & 2, 0);
    assert!(caps.WaveOps.as_bool() && (caps.WaveLaneCountMin..=caps.WaveLaneCountMax).contains(&host_wave));
    println!("REDUCE_DEVICE\t{profile}\tflags={:x}\tmin={}\tmax={}", description.Flags, caps.WaveLaneCountMin, caps.WaveLaneCountMax);

    let out = output_dir();
    let mode = if masked { "masked" } else { "full" };
    let mut report = String::from("pattern\tcase\tmask\ta\tb\tlane\tactive\twant\tgot\n");
    let mut mismatches = Vec::new();
    for pattern in PATTERNS {
        let shader = translate(pattern, masked, WIDTH as u32, host_wave, true).expect("supported shader");
        save(&out, &format!("{}-wave{host_wave}-{mode}-group{WIDTH}.dxil", pattern.label()), &shader.dxil);
        let masks = if masked { &MASKS[..] } else { &[u64::MAX][..] };
        let cases: Vec<_> = masks.iter().flat_map(|&mask| PARAMETERS.map(|(a, b)| [mask as u32, (mask >> 32) as u32, a, b])).collect();
        let scores = run_reduce(&host, &shader, &cases, None).expect("GPU dispatch and readback");
        assert_eq!(scores.len(), cases.len() * WIDTH);
        for (index, ([lo, hi, a, b], words)) in cases.into_iter().zip(scores.chunks_exact(WIDTH)).enumerate() {
            let mask = (u64::from(hi) << 32) | u64::from(lo);
            let sum = expected(pattern, mask, a, b);
            for (lane, &got) in words.iter().enumerate() {
                let active = mask & (1 << lane) != 0;
                let want = if active { u32::from(sum) } else { SENTINEL };
                if got != want {
                    mismatches.push((pattern, index, lane, want, got));
                }
                use std::fmt::Write;
                writeln!(&mut report, "{}\t{index}\t{mask:016x}\t{a}\t{b}\t{lane}\t{}\t{want:08x}\t{got:08x}", pattern.label(), u8::from(active)).unwrap();
            }
        }
    }
    save(&out, "readback.tsv", report.as_bytes());
    assert!(mismatches.is_empty(), "{} failures: {:?}", mismatches.len(), &mismatches[..mismatches.len().min(12)]);
}
