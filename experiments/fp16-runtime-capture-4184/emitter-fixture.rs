// SPDX-License-Identifier: GPL-3.0-or-later
use super::*;
use std::path::Path;

#[cfg(feature = "diagnostics")]
use super::super::super::fp16_wave_probe::{Layout, Widths, with_capture};
#[cfg(not(feature = "diagnostics"))]
type Layout = ();

const FIXTURE: &[u8] = b"larp-fp16-wave-probe-self-authored-fixture:v1";
const UNSELECTED: &[u8] = b"synthetic container outside the FP16 wave allowlist";
const SENTINEL: u32 = 0x5a3c_a5c3;

fn lanes() -> u32 {
    let width = std::env::var("FP16_EMITTER_WIDTH")
        .unwrap()
        .parse()
        .unwrap();
    assert!(matches!(width, 32 | 64));
    width
}

#[derive(Clone, Copy)]
enum Op {
    Fma,
    Fmac,
    PackedFma,
}

#[derive(Clone, Copy)]
struct Scenario {
    name: &'static str,
    op: Op,
    rounding: usize,
    omod: u32,
    alternate: bool,
    threads: Option<u32>,
    lo: [u16; 3],
    hi: [u16; 3],
    hits: [bool; 2],
}

const MID: [u16; 3] = [0x3c00, 0x3c00, 0x1000]; // 1 + 2^-11
const EXACT: [u16; 3] = [0x3c00, 0x3c00, 0]; // exactly 1
const MID_SUB: [u16; 3] = [0x0400, 0x1000, 0]; // exactly 2^-25
const MIN_SUB: [u16; 3] = [0x0400, 0x1400, 0]; // exactly 2^-24
const DOUBLE_SUB: [u16; 3] = [0x0400, 0x1800, 0]; // exactly 2^-23

const SCENARIOS: [Scenario; 9] = [
    Scenario {
        name: "fma-rne-mixed",
        op: Op::Fma,
        rounding: 0,
        omod: 0,
        alternate: true,
        threads: None,
        lo: MID,
        hi: EXACT,
        hits: [true, false],
    },
    Scenario {
        name: "fmac-rtz-mixed",
        op: Op::Fmac,
        rounding: 1,
        omod: 0,
        alternate: true,
        threads: None,
        lo: EXACT,
        hi: MID,
        hits: [true, false],
    },
    Scenario {
        name: "packed-rne-split",
        op: Op::PackedFma,
        rounding: 0,
        omod: 0,
        alternate: false,
        threads: None,
        lo: MID,
        hi: EXACT,
        hits: [true, false],
    },
    Scenario {
        name: "packed-rtz-split",
        op: Op::PackedFma,
        rounding: 1,
        omod: 0,
        alternate: false,
        threads: None,
        lo: MID,
        hi: EXACT,
        hits: [false, true],
    },
    Scenario {
        name: "packed-rne-partial",
        op: Op::PackedFma,
        rounding: 0,
        omod: 0,
        alternate: true,
        threads: Some(9),
        lo: MID,
        hi: EXACT,
        hits: [true, false],
    },
    Scenario {
        name: "fma-rtz-subnormal-bound",
        op: Op::Fma,
        rounding: 1,
        omod: 0,
        alternate: true,
        threads: None,
        lo: MIN_SUB,
        hi: MID_SUB,
        hits: [true, false],
    },
    Scenario {
        name: "fma-rtz-half-scale",
        op: Op::Fma,
        rounding: 1,
        omod: 3,
        alternate: true,
        threads: None,
        lo: DOUBLE_SUB,
        hi: MIN_SUB,
        hits: [true, false],
    },
    Scenario {
        name: "fma-rne-subnormal-bound",
        op: Op::Fma,
        rounding: 0,
        omod: 0,
        alternate: true,
        threads: None,
        lo: MID_SUB,
        hi: [0x0400, 0x0c00, 0],
        hits: [true, false],
    },
    Scenario {
        name: "fma-rne-outside",
        op: Op::Fma,
        rounding: 0,
        omod: 0,
        alternate: true,
        threads: None,
        lo: [0; 3],
        hi: [0x7bff, 0x7bff, 0],
        hits: [false, false],
    },
];

fn vop2(op: u8, dst: u8, a: u16, b: u8) -> u32 {
    u32::from(op) << 25 | u32::from(dst) << 17 | u32::from(b) << 9 | u32::from(a)
}

fn vop3(op: u16, dst: u8, a: u16, b: u16, c: u16) -> [u32; 2] {
    [
        0x35 << 26 | u32::from(op) << 16 | u32::from(dst),
        u32::from(a) | u32::from(b) << 9 | u32::from(c) << 18,
    ]
}

fn build(scenario: Scenario, selected: bool, capture: bool) -> (HostShader, u32, Option<Layout>) {
    let mut code = vec![
        vop1(1, 6, sgpr(5)), // v6 = workgroup X.
        vop2(0x1a, 6, 128 + lanes().ilog2() as u16, 6),
        vop2(0x1c, 6, vgpr(0), 6), // v0 is thread X; stores are disjoint by group.
        vop2(0x1a, 7, 130, 6),     // v7 = result byte offset.
        s_mov_b32(5, 128),         // Extend s4's table pointer with a zero high dword.
    ];
    code.extend(s_load_dwordx4(8, 4));
    code.extend(vop3(0x365, 5, 193, 128, 128)); // v5 = mbcnt_lo(-1, 0).
    if lanes() == 64 {
        code.extend(vop3(0x366, 5, 193, vgpr(5), 128)); // v5 = mbcnt_hi(-1, v5).
    }

    let mode = [0, 3][scenario.rounding]; // RNE and RTZ in MODE[3:2].
    code.push(0xbfa4_0000 | mode << 2);

    // Root constants pack two different cases. Rotate their words by 16
    // in odd physical lanes, so arithmetic inputs vary inside the wave.
    if scenario.alternate {
        code.push(vop2(0x1b, 6, 129, 5)); // v6 = v5 & 1.
        code.push(vop2(0x1a, 6, 132, 6)); // v6 <<= 4.
    }
    for i in 0..3u8 {
        code.push(vop1(1, i + 1, sgpr(i)));
        if scenario.alternate {
            let data = vgpr(i + 1);
            code.extend(vop3(0x14e, i + 1, data, data, vgpr(6))); // v_alignbit_b32.
        }
    }
    code.push(vop1(1, 0, vgpr(3))); // Accumulator and scalar destination's preserved high half.
    let site_offset = code.len() as u32 * 4;
    match scenario.op {
        Op::Fma => {
            let mut words = vop3(0x34b, 0, vgpr(1), vgpr(2), vgpr(3));
            words[1] |= scenario.omod << 27;
            code.extend(words);
        }
        Op::Fmac => code.push(vop2(0x36, 0, vgpr(1), 2)),
        Op::PackedFma => {
            let src = u32::from(vgpr(1)) | u32::from(vgpr(2)) << 9 | u32::from(vgpr(3)) << 18;
            // op_sel_hi selects the upper half of each packed operand.
            code.extend([0x33 << 26 | 0x0e << 16 | 1 << 14, src | 3 << 27]);
        }
    }

    let mut store = mubuf(0x1c, 0, 7, 8, false, 0);
    store[0] |= 1 << 12; // OFFEN: this lane's offset supplies the byte address.
    code.extend(store);
    code.push(S_ENDPGM);
    let native = NativeProgram {
        stage: HwStage::Cs,
        wave64: lanes() == 64,
        vgprs: 9,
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
            threads: [scenario.threads.unwrap_or_else(lanes), 1, 1],
        }),
        code: code.iter().flat_map(|word| word.to_le_bytes()).collect(),
    };
    let p = ir::build(&native.code, native.wave64, native.vgprs).expect("build GFX10 IR");
    let st = structure::structure(&p).expect("structure GFX10 IR");
    let res =
        resource::track(&p, &native.layout, native.stage, Some(&st)).expect("track resources");
    let io = io::raise(&p, &native).expect("raise compute inputs and outputs");
    let raw = if selected { FIXTURE } else { UNSELECTED };
    let container = crate::dxbc::Container {
        digest: [0; 16],
        version: (0, 0),
        size: raw.len(),
        parts: Vec::new(),
        raw,
    };
    let emit = || super::super::super::emit(&container, &native, &p, &st, &io, &res);
    #[cfg(feature = "diagnostics")]
    if capture {
        let widths = Widths::new(32, lanes()).unwrap();
        if selected {
            let (shader, layout) = with_capture(widths, emit).expect("instrumented emitter");
            return (shader, site_offset, Some(layout));
        }
        assert!(matches!(with_capture(widths, emit), Err("no eligible FP16 site in this shader form")));
    }
    #[cfg(not(feature = "diagnostics"))]
    let _ = capture;
    (emit().expect("ordinary Larp emitter"), site_offset, None)
}

fn setup() -> std::path::PathBuf {
    super::super::super::set_host_nvidia(lanes() == 32);
    super::super::super::set_host_max_wave(lanes());
    let dir = std::path::PathBuf::from(std::env::var_os("FP16_EMITTER_OUTPUT").unwrap());
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

fn save_shader(dir: &Path, name: &str, shader: &HostShader) {
    std::fs::write(dir.join(format!("{name}.dxil")), &shader.dxil).unwrap();
    let mut metadata = shader.clone();
    metadata.dxil.clear();
    std::fs::write(
        dir.join(format!("{name}.bindings")),
        format!("{metadata:#?}\n"),
    )
    .unwrap();
}

#[test]
#[ignore = "writes DXIL and root binding metadata to the fixture output directory"]
fn emit_fp16_wave_fixture() {
    let _lock = super::super::super::host::GPU_TEST_LOCK.lock().unwrap();
    let dir = setup();
    for scenario in SCENARIOS {
        let off = build(scenario, true, false).0;
        let on = build(scenario, true, true).0;
        assert_eq!(
            off,
            build(scenario, true, false).0,
            "capture leaked past its scope"
        );
        assert_eq!(
            off,
            build(scenario, false, true).0,
            "unselected shader changed"
        );
        #[cfg(feature = "diagnostics")]
        {
            use super::super::super::fp16_wave_probe::SLOT;
            assert_eq!(on.root_uavs, [SLOT]);
            assert!(off.root_uavs.is_empty());
            let mut bindings = on.clone();
            bindings.dxil.clone_from(&off.dxil);
            bindings.root_uavs.clear();
            assert_eq!(bindings, off, "capture changed unrelated host metadata");
            assert_ne!(on.dxil, off.dxil);
        }
        #[cfg(not(feature = "diagnostics"))]
        assert_eq!(off, on);
        save_shader(&dir, &format!("{}-off", scenario.name), &off);
        save_shader(&dir, &format!("{}-on", scenario.name), &on);
    }
}

#[cfg(feature = "diagnostics")]
mod readback {
    use super::super::super::super::fp16_wave_probe::SLOT;
    use super::*;

    fn upload(device: &ID3D12Device, bytes: u64, word: u32) -> ID3D12Resource {
        let resource = buffer(
            device,
            bytes,
            D3D12_HEAP_TYPE_UPLOAD,
            D3D12_RESOURCE_STATE_GENERIC_READ,
        );
        // The upload range is fully allocated and unmapped before GPU use.
        unsafe {
            let mut ptr = std::ptr::null_mut();
            resource.Map(0, None, Some(&mut ptr)).unwrap();
            std::slice::from_raw_parts_mut(ptr.cast::<u32>(), (bytes / 4) as usize).fill(word);
            resource.Unmap(0, None);
        }
        resource
    }

    fn copy_words(resource: &ID3D12Resource, words: usize) -> Vec<u32> {
        // The caller has fenced the copy and supplied the size of the destination.
        unsafe {
            let mut ptr = std::ptr::null_mut();
            resource.Map(0, None, Some(&mut ptr)).unwrap();
            let result = std::slice::from_raw_parts(ptr.cast::<u32>(), words).to_vec();
            resource.Unmap(0, Some(&D3D12_RANGE { Begin: 0, End: 0 }));
            result
        }
    }

    fn dispatch(
        host: &Host,
        shader: &HostShader,
        scenario: Scenario,
        groups: u32,
        bytes: usize,
    ) -> (Vec<u32>, Vec<u32>) {
        let probe_bytes = bytes as u64 + 64;
        let device = &host.device;
        let (root, pso) = host
            .compute_pipeline(shader)
            .expect("ordinary root signature and PSO");
        let target_bytes = u64::from(groups) * u64::from(lanes()) * 4;
        let target = buffer(
            device,
            target_bytes,
            D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_COPY_DEST,
        );
        let probe = buffer(
            device,
            probe_bytes,
            D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_COPY_DEST,
        );
        let back = buffer(
            device,
            target_bytes,
            D3D12_HEAP_TYPE_READBACK,
            D3D12_RESOURCE_STATE_COPY_DEST,
        );
        let probe_back = buffer(
            device,
            probe_bytes,
            D3D12_HEAP_TYPE_READBACK,
            D3D12_RESOURCE_STATE_COPY_DEST,
        );
        let preload = upload(device, target_bytes, SENTINEL);
        let zeros = upload(device, probe_bytes, 0);

        // D3D12 resources and signatures are live through the owning queue's fence.
        unsafe {
            let queue: ID3D12CommandQueue = device
                .CreateCommandQueue(&D3D12_COMMAND_QUEUE_DESC {
                    Type: D3D12_COMMAND_LIST_TYPE_DIRECT,
                    ..Default::default()
                })
                .unwrap();
            let alloc: ID3D12CommandAllocator = device
                .CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT)
                .unwrap();
            let list: ID3D12GraphicsCommandList = device
                .CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, &alloc, None)
                .unwrap();
            let heap: ID3D12DescriptorHeap = device
                .CreateDescriptorHeap(&D3D12_DESCRIPTOR_HEAP_DESC {
                    Type: D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV,
                    NumDescriptors: 1,
                    Flags: D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE,
                    NodeMask: 0,
                })
                .unwrap();
            let uav = D3D12_UNORDERED_ACCESS_VIEW_DESC {
                Format: DXGI_FORMAT_R32_TYPELESS,
                ViewDimension: D3D12_UAV_DIMENSION_BUFFER,
                Anonymous: D3D12_UNORDERED_ACCESS_VIEW_DESC_0 {
                    Buffer: D3D12_BUFFER_UAV {
                        NumElements: (target_bytes / 4) as u32,
                        Flags: D3D12_BUFFER_UAV_FLAG_RAW,
                        ..Default::default()
                    },
                },
            };
            device.CreateUnorderedAccessView(
                &target,
                None,
                Some(&uav),
                heap.GetCPUDescriptorHandleForHeapStart(),
            );
            list.SetDescriptorHeaps(&[Some(heap.clone())]);
            list.SetComputeRootSignature(&root);
            list.SetPipelineState(&pso);

            // Match the slot/kind ordering used by Host::root_signature_for.
            let mut views: Vec<_> = shader
                .root_cbvs
                .iter()
                .map(|&slot| (slot, 0))
                .chain(shader.root_srvs.iter().map(|&slot| (slot, 1)))
                .chain(shader.root_uavs.iter().map(|&slot| (slot, 2)))
                .collect();
            views.sort_unstable();
            views.dedup();
            let zero_va = zeros.GetGPUVirtualAddress();
            for (i, &(slot, kind)) in views.iter().enumerate() {
                let param = (i + 1) as u32;
                match kind {
                    0 => list.SetComputeRootConstantBufferView(param, zero_va),
                    1 => list.SetComputeRootShaderResourceView(param, zero_va),
                    2 if slot == SLOT => {
                        list.SetComputeRootUnorderedAccessView(param, probe.GetGPUVirtualAddress())
                    }
                    _ => panic!("unexpected root binding {slot}:{kind}"),
                }
            }

            let inputs: [u32; 3] = std::array::from_fn(|i| {
                u32::from(scenario.lo[i]) | (u32::from(scenario.hi[i]) << 16)
            });
            let mut user = vec![0u32; shader.user_data_dwords() as usize];
            for u in &shader.user_data {
                user[u.index as usize] = match (u.root, u.slot) {
                    (RootType::Constants, 0) => inputs[u.dword as usize],
                    (RootType::Table, 1) => 0,
                    (RootType::Other(crate::emit::USER_ZERO | crate::emit::USER_GROUP_BASE), 0) => {
                        0
                    }
                    other => panic!("unexpected user data {other:?}"),
                };
            }
            list.CopyBufferRegion(&target, 0, &preload, 0, target_bytes);
            list.CopyBufferRegion(&probe, 0, &zeros, 0, probe_bytes);
            list.ResourceBarrier(&[&target, &probe].map(|r| {
                transition(
                    r,
                    D3D12_RESOURCE_STATE_COPY_DEST,
                    D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                )
            }));
            list.SetComputeRoot32BitConstants(0, user.len() as u32, user.as_ptr().cast(), 0);
            list.Dispatch(groups, 1, 1);
            list.ResourceBarrier(&[&target, &probe].map(|r| {
                transition(
                    r,
                    D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                    D3D12_RESOURCE_STATE_COPY_SOURCE,
                )
            }));
            list.CopyBufferRegion(&back, 0, &target, 0, target_bytes);
            list.CopyBufferRegion(&probe_back, 0, &probe, 0, probe_bytes);
            list.Close().unwrap();
            queue.ExecuteCommandLists(&[Some(list.cast().unwrap())]);
            let fence: ID3D12Fence = device.CreateFence(0, D3D12_FENCE_FLAG_NONE).unwrap();
            queue.Signal(&fence, 1).unwrap();
            let start = std::time::Instant::now();
            while fence.GetCompletedValue() < 1 {
                device
                    .GetDeviceRemovedReason()
                    .expect("device alive during capture");
                assert!(start.elapsed().as_secs() < 20, "capture fence timed out");
                std::thread::yield_now();
            }
            device
                .GetDeviceRemovedReason()
                .expect("device alive after capture");
        }
        (
            copy_words(&back, (target_bytes / 4) as usize),
            copy_words(&probe_back, (probe_bytes / 4) as usize),
        )
    }

    fn expected(
        scenario: Scenario,
        offset: u32,
        groups: u32,
    ) -> std::collections::BTreeMap<[u32; 4], u32> {
        let operations: &[u32] = match scenario.op {
            Op::Fma => &[0],
            Op::Fmac => &[1],
            Op::PackedFma => &[2, 3],
        };
        let threads = scenario.threads.unwrap_or_else(lanes);
        operations
            .iter()
            .map(|&op| {
                let high = usize::from(op == 3);
                let lo_hit = u32::from(scenario.hits[high]);
                let hi_hit = u32::from(scenario.hits[high ^ 1]);
                let hits = if scenario.alternate {
                    threads.div_ceil(2) * lo_hit + threads / 2 * hi_hit
                } else {
                    threads * lo_hit
                };
                (
                    [0x4000_0000 | op << 26 | offset, lanes(), threads, hits],
                    groups,
                )
            })
            .collect()
    }

    fn save_words(dir: &Path, label: &str, result: &[u32]) {
        let bytes: Vec<_> = result.iter().flat_map(|word| word.to_le_bytes()).collect();
        std::fs::write(dir.join(format!("{label}.bin")), bytes).unwrap();
    }

    #[test]
    #[ignore = "uses the expected physical D3D12 SM 6.6 GPU"]
    fn read_fp16_wave_fixture() {
        use std::fmt::Write;
        let _lock = super::super::super::super::host::GPU_TEST_LOCK
            .lock()
            .unwrap();
        let dir = setup();
        let expected_pci =
            u32::from_str_radix(&std::env::var("FP16_EMITTER_PCI").unwrap(), 16).unwrap();
        let host = device(false).expect("physical D3D12 SM 6.6 adapter");
        // DXGI calls on the device and factory created above.
        let desc = unsafe {
            let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
            factory
                .EnumAdapterByLuid::<IDXGIAdapter1>(host.device.GetAdapterLuid())
                .unwrap()
                .GetDesc1()
                .unwrap()
        };
        let vendor = if lanes() == 64 { 0x1002 } else { 0x10de };
        assert_eq!(
            (desc.VendorId, desc.DeviceId, desc.Flags & 2),
            (vendor, expected_pci, 0)
        );
        println!(
            "DEVICE pci={:04x}:{:04x} requested_wave={}",
            desc.VendorId,
            desc.DeviceId,
            lanes()
        );

        let mut rows = String::from(
            "scenario\tprogram-index\topcode-tag\tbyte-offset\twidth\tactive\thits\twaves\n",
        );
        for scenario in SCENARIOS {
            let off = build(scenario, true, false).0;
            let (on, offset, layout) = build(scenario, true, true);
            let layout = layout.unwrap();
            let groups = 11;
            let (original, empty) = dispatch(&host, &off, scenario, groups, 8);
            let (probed, raw) = dispatch(&host, &on, scenario, groups, layout.bytes());
            assert_eq!(original, probed, "{} arithmetic", scenario.name);
            assert!(empty.iter().all(|&word| word == 0));
            for row in original.chunks_exact(lanes() as usize) {
                let active = scenario.threads.unwrap_or_else(lanes) as usize;
                assert!(
                    row[..active].iter().all(|&word| word != SENTINEL),
                    "unwritten rows"
                );
                assert!(
                    row[active..].iter().all(|&word| word == SENTINEL),
                    "inactive rows wrote results"
                );
            }
            let end = layout.bytes() / 4;
            let decoded = layout.histogram(&raw[..end]).expect("complete wave window");
            let old = std::path::PathBuf::from(std::env::var_os("FP16_APPEND_READBACK").unwrap());
            let bytes = std::fs::read(old.join(format!("{}.bin", scenario.name))).unwrap();
            let words: Vec<_> = bytes.chunks_exact(4).map(|b| u32::from_le_bytes(b.try_into().unwrap())).collect();
            let [count, overflow] = words[..2] else { unreachable!() };
            assert_eq!(overflow, 0);
            let mut appended = std::collections::BTreeMap::new();
            for record in words[2..2 + count as usize * 4].chunks_exact(4) {
                let key: [u32; 4] = record.try_into().unwrap();
                *appended.entry(key).or_insert(0) += 1;
            }
            assert_eq!(decoded, appended, "{} differs from the sealed raw capture", scenario.name);
            assert_eq!(
                decoded,
                expected(scenario, offset, groups),
                "{}",
                scenario.name
            );
            assert!(
                raw[end..].iter().all(|&word| word == 0),
                "write past the capture"
            );
            for ([site, width, active, hits], waves) in decoded {
                writeln!(
                    rows,
                    "{}\t{}\t{}\t{}\t{width}\t{active}\t{hits}\t{waves}",
                    scenario.name,
                    site >> 28,
                    (site >> 26) & 3,
                    site & 0x03ff_ffff
                )
                .unwrap();
            }
            save_words(&dir, scenario.name, &raw);
        }

        std::fs::write(dir.join("histogram.tsv"), rows).unwrap();
        println!(
            "CAPTURE {} scenarios, all 132 visits identical to the sealed ordered records",
            SCENARIOS.len()
        );
    }
}
