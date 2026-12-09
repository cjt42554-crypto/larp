// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-License-Identifier: GPL-3.0-or-later
//! Standalone D3D12 probe placed inside `emit::buffer_tests::gpu` in a scratch checkout.
//! It builds synthetic GFX10 instructions through the real LarpCity emitter.

use super::*;
use std::path::Path;

const THREADS: u32 = 64;
const GROUPS: u32 = 512;
const WARMUPS: u32 = 8;
const SAMPLES: u32 = 24;

#[derive(Clone, Copy)]
struct Case {
    inputs: [u32; 3],
    rn: u16,
    rz: u16,
}

#[derive(Clone, Copy)]
enum Instruction {
    Fma,
    Fmac,
    Packed,
}

impl Instruction {
    fn name(self) -> &'static str {
        match self {
            Self::Fma => "fma",
            Self::Fmac => "fmac",
            Self::Packed => "packed",
        }
    }
}

fn vop2(op: u8, dst: u8, a: u16, b: u8) -> u32 {
    u32::from(op) << 25 | u32::from(dst) << 17 | u32::from(b) << 9 | u32::from(a)
}

fn fma(dst: u8, lhs: u8, rhs: u8, addend: u8, packed: bool) -> [u32; 2] {
    let src = u32::from(vgpr(lhs)) | u32::from(vgpr(rhs)) << 9 | u32::from(vgpr(addend)) << 18;
    if packed {
        // Read the low halves for the low result and the high halves for the high result.
        [0x33 << 26 | 0x0e << 16 | 1 << 14 | u32::from(dst), src | 3 << 27]
    } else {
        [0x35 << 26 | 0x34b << 16 | u32::from(dst), src]
    }
}

fn correctness_body(op: Instruction, rtz: bool) -> Vec<u32> {
    let mut words = Vec::new();
    if rtz {
        // MODE[3:2] = 3, MODE[1:0] = 0.
        words.push(0xbf80_0000 | 0x24 << 16 | 12);
    }
    match op {
        Instruction::Fma => words.extend(fma(0, 1, 2, 3, false)),
        Instruction::Fmac => {
            words.push(vop1(0x01, 0, vgpr(3)));
            words.push(vop2(0x36, 0, vgpr(1), 2));
        }
        Instruction::Packed => words.extend(fma(0, 1, 2, 3, true)),
    }
    words
}

fn equal_half(got: u16, expected: u16) -> bool {
    got == expected || ((got & 0x7fff) > 0x7c00 && (expected & 0x7fff) > 0x7c00)
}

fn read_cases(path: &Path) -> Vec<Case> {
    std::fs::read_to_string(path)
        .expect("read fixture file")
        .lines()
        .filter(|line| !line.trim().is_empty() && !line.starts_with('#'))
        .map(|line| {
            let nums: Vec<u16> = line.split_whitespace()
                .map(|word| u16::from_str_radix(word, 16).expect("hex number"))
                .collect();
            assert_eq!(nums.len(), 5, "expected a b c rn rz");
            Case {
                inputs: [u32::from(nums[0]), u32::from(nums[1]), u32::from(nums[2])],
                rn: nums[3],
                rz: nums[4],
            }
        })
        .collect()
}

fn correctness(host: &Host, cases: &[Case], output: &Path, wave64: bool) {
    for rtz in [false, true] {
        let rounding = if rtz { "rz" } else { "rn" };
        for op in [Instruction::Fma, Instruction::Fmac, Instruction::Packed] {
            let packed = matches!(op, Instruction::Packed);
            let body = correctness_body(op, rtz);
            let shader = build_cs_with(&body, false, [1, 1, 1], wave64, true);
            let label = format!("wave{}-{}-{}", if wave64 { 64 } else { 32 }, rounding, op.name());
            std::fs::write(output.join(format!("{label}.dxil")), &shader.dxil).expect("write DXIL");

            // Every input appears once in each packed lane, paired with a distinct index.
            let partner = |i| (i + cases.len() / 2) % cases.len();
            let inputs: Vec<[u32; 4]> = cases.iter().enumerate().map(|(i, lo)| {
                let hi = &cases[partner(i)];
                std::array::from_fn(|j| {
                    if j == 3 {
                        0
                    } else {
                        lo.inputs[j] | if packed { hi.inputs[j] << 16 } else { 0 }
                    }
                })
            }).collect();
            let results: Vec<u32> = inputs.chunks(512).flat_map(|chunk| {
                run(host, &shader, chunk, None).expect("dispatch correctness shader")
            }).collect();
            let mut mismatches = [0, 0];
            let mut evidence = String::new();
            for (i, got) in results.iter().copied().enumerate() {
                for lane in 0..if packed { 2 } else { 1 } {
                    let case = if lane == 0 { cases[i] } else { cases[partner(i)] };
                    let word = (got >> (16 * lane)) as u16;
                    let expected = if rtz { case.rz } else { case.rn };
                    if !equal_half(word, expected) {
                        mismatches[lane] += 1;
                        let [a, b, c] = case.inputs;
                        use std::fmt::Write;
                        writeln!(evidence, "{lane} {i} {a:04x} {b:04x} {c:04x} {expected:04x} {word:04x}").unwrap();
                    }
                }
            }
            std::fs::write(output.join(format!("{label}.mismatches.txt")), evidence).unwrap();
            let raw: Vec<u8> = results.iter().flat_map(|word| word.to_le_bytes()).collect();
            std::fs::write(output.join(format!("{label}.bin")), raw).unwrap();
            println!("check {label}: cases={} mismatches={mismatches:?} dxil={}", cases.len(), shader.dxil.len());
        }
    }
}

fn timing_shader(wave64: bool, independent: bool) -> HostShader {
    let mut code = vec![vop1(0x01, 7, sgpr(5)), s_mov_b32(5, 0x80)];
    code.extend(s_load_dwordx4(12, 4));
    // v7 = flattened thread index, v8 = its distinct 16-byte output address.
    code.push(vop2(0x1a, 7, 128 + 6, 7));
    code.push(vop2(0x1c, 7, vgpr(0), 7));
    code.push(vop2(0x1a, 8, 128 + 4, 7));

    // A per-thread input perturbation confined to the low significand bits in both halves.
    code.extend([vop2(0x1b, 7, 255, 7), 0x0007_0007]);
    code.push(vop2(0x1c, 1, sgpr(0), 7));
    code.push(vop1(0x01, 2, sgpr(1)));
    code.push(vop2(0x1c, 3, sgpr(2), 7));
    for j in 1..=3 {
        code.extend([vop2(0x1d, 3 + j, 255, 3), u32::from(j) * 0x0010_0010]);
    }
    for i in 0..32 {
        let acc = 3 + if independent { i % 4 } else { 0 };
        code.extend(fma(acc, 1, 2, acc, true));
    }
    // A single raw store retains all four accumulators in both versions.
    let mut store = mubuf(0x1e, 3, 8, 12, false, 0);
    store[0] |= 1 << 12;
    code.extend(store);
    code.push(S_ENDPGM);

    let native = NativeProgram {
        stage: HwStage::Cs,
        wave64,
        vgprs: 12,
        layout: vec![
            RootParam { root: RootType::Constants, table_offset_dwords: 0, sgprs: 4, base_register: 0, user_data: 0, slot: 0 },
            RootParam { root: RootType::Table, table_offset_dwords: 0, sgprs: 1, base_register: 0, user_data: 4, slot: 1 },
        ],
        used: vec![UsedResource {
            kind: ResourceType::Uav, root: RootType::Table, table_offset_dwords: 0, lower_bound: 0,
            stride: 0, dwords: 4, user_data: 4, slot: 1,
        }],
        io: StageIo::Cs(ComputeIo { rsrc2: (5 << 1) | (1 << 7), threads: [THREADS, 1, 1] }),
        code: code.iter().flat_map(|word| word.to_le_bytes()).collect(),
    };
    let p = ir::build(&native.code, native.wave64, native.vgprs).unwrap();
    let st = structure::structure(&p).unwrap();
    let res = resource::track(&p, &native.layout, native.stage, Some(&st)).unwrap();
    let io = io::raise(&p, &native).unwrap();
    let cont = crate::dxbc::Container { digest: [0; 16], version: (0, 0), size: 0, parts: Vec::new(), raw: &[] };
    super::super::super::emit(&cont, &native, &p, &st, &io, &res).expect("emit timing shader")
}

fn measure(host: &Host, shader: &HostShader) -> (Vec<f64>, Vec<u8>) {
    let (root, pso) = host.compute_pipeline(shader).expect("create timing pipeline");
    let device = &host.device;
    let bytes = u64::from(THREADS * GROUPS * 16);
    let count = WARMUPS + SAMPLES;
    // D3D12 objects and their memory stay live through the fence wait.
    unsafe {
        let queue: ID3D12CommandQueue = device.CreateCommandQueue(&D3D12_COMMAND_QUEUE_DESC {
            Type: D3D12_COMMAND_LIST_TYPE_DIRECT, ..Default::default()
        }).unwrap();
        let alloc: ID3D12CommandAllocator = device.CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT).unwrap();
        let list: ID3D12GraphicsCommandList = device.CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, &alloc, None).unwrap();
        let mut queries = None::<ID3D12QueryHeap>;
        device.CreateQueryHeap(&D3D12_QUERY_HEAP_DESC {
            Type: D3D12_QUERY_HEAP_TYPE_TIMESTAMP, Count: count * 2, NodeMask: 0,
        }, &mut queries).unwrap();
        let queries = queries.unwrap();
        let stamps = buffer(device, u64::from(count) * 16, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
        let target = buffer(device, bytes, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        let back = buffer(device, bytes, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
        let zeros = buffer(device, 1 << 16, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
        let mut ptr = std::ptr::null_mut();
        zeros.Map(0, None, Some(&mut ptr)).unwrap();
        std::ptr::write_bytes(ptr.cast::<u8>(), 0, 1 << 16);
        zeros.Unmap(0, None);

        let heap: ID3D12DescriptorHeap = device.CreateDescriptorHeap(&D3D12_DESCRIPTOR_HEAP_DESC {
            Type: D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV, NumDescriptors: 1,
            Flags: D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE, NodeMask: 0,
        }).unwrap();
        let uav = D3D12_UNORDERED_ACCESS_VIEW_DESC {
            Format: DXGI_FORMAT_R32_TYPELESS,
            ViewDimension: D3D12_UAV_DIMENSION_BUFFER,
            Anonymous: D3D12_UNORDERED_ACCESS_VIEW_DESC_0 {
                Buffer: D3D12_BUFFER_UAV {
                    FirstElement: 0, NumElements: (bytes / 4) as u32, Flags: D3D12_BUFFER_UAV_FLAG_RAW,
                    ..Default::default()
                },
            },
        };
        device.CreateUnorderedAccessView(&target, None, Some(&uav), heap.GetCPUDescriptorHandleForHeapStart());
        list.SetDescriptorHeaps(&[Some(heap.clone())]);
        list.SetComputeRootSignature(&root);
        list.SetPipelineState(&pso);

        let mut views: Vec<(u8, u8)> = shader.root_cbvs.iter().map(|&slot| (slot, 0))
            .chain(shader.root_srvs.iter().map(|&slot| (slot, 1))).collect();
        views.sort_unstable();
        views.dedup();
        assert!(shader.root_uavs.is_empty(), "expected descriptor-indexed output");
        for (i, &(_, kind)) in views.iter().enumerate() {
            let param = 1 + i as u32;
            let addr = zeros.GetGPUVirtualAddress();
            if kind == 0 {
                list.SetComputeRootConstantBufferView(param, addr);
            } else {
                list.SetComputeRootShaderResourceView(param, addr);
            }
        }
        let input = [0x2800_2400, 0xbd00_3c00, 0xbc00_3c00, 0];
        let mut ud = vec![0u32; shader.user_data_dwords().max(1) as usize];
        for u in &shader.user_data {
            ud[u.index as usize] = match (u.root, u.slot) {
                (RootType::Constants, 0) => input[u.dword as usize],
                (RootType::Table, 1)
                | (RootType::Other(crate::emit::USER_ZERO | crate::emit::USER_GROUP_BASE), 0) => 0,
                other => panic!("unexpected user data {other:?}"),
            };
        }
        list.SetComputeRoot32BitConstants(0, ud.len() as u32, ud.as_ptr().cast(), 0);
        let barrier = D3D12_RESOURCE_BARRIER {
            Type: D3D12_RESOURCE_BARRIER_TYPE_UAV,
            Flags: D3D12_RESOURCE_BARRIER_FLAG_NONE,
            Anonymous: D3D12_RESOURCE_BARRIER_0 {
                UAV: std::mem::ManuallyDrop::new(D3D12_RESOURCE_UAV_BARRIER {
                    pResource: std::mem::transmute_copy(&target),
                }),
            },
        };
        for i in 0..count {
            list.EndQuery(&queries, D3D12_QUERY_TYPE_TIMESTAMP, i * 2);
            list.Dispatch(GROUPS, 1, 1);
            list.EndQuery(&queries, D3D12_QUERY_TYPE_TIMESTAMP, i * 2 + 1);
            list.ResourceBarrier(std::slice::from_ref(&barrier));
        }
        list.ResolveQueryData(&queries, D3D12_QUERY_TYPE_TIMESTAMP, 0, count * 2, &stamps, 0);
        list.ResourceBarrier(&[transition(&target, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_SOURCE)]);
        list.CopyBufferRegion(&back, 0, &target, 0, bytes);
        list.Close().unwrap();
        queue.ExecuteCommandLists(&[Some(list.cast().unwrap())]);
        let fence: ID3D12Fence = device.CreateFence(0, D3D12_FENCE_FLAG_NONE).unwrap();
        queue.Signal(&fence, 1).unwrap();
        let start = std::time::Instant::now();
        while fence.GetCompletedValue() < 1 {
            device.GetDeviceRemovedReason().expect("device removed");
            assert!(start.elapsed().as_secs() < 60, "timed dispatch did not complete");
            std::thread::yield_now();
        }
        let frequency = queue.GetTimestampFrequency().unwrap() as f64;
        stamps.Map(0, None, Some(&mut ptr)).unwrap();
        let ticks = std::slice::from_raw_parts(ptr.cast::<u64>(), (count * 2) as usize);
        let times = ticks.chunks_exact(2).skip(WARMUPS as usize).map(|t| {
            assert!(t[1] > t[0], "expected positive GPU duration");
            (t[1] - t[0]) as f64 * 1e6 / frequency
        }).collect();
        stamps.Unmap(0, None);
        back.Map(0, None, Some(&mut ptr)).unwrap();
        let words = std::slice::from_raw_parts(ptr.cast::<u8>(), bytes as usize).to_vec();
        back.Unmap(0, None);
        assert!(words.chunks_exact(16).all(|thread| thread.iter().any(|n| *n != 0)),
            "one or more work items did not write their output");
        (times, words)
    }
}

fn median(values: &[f64]) -> f64 {
    let mut sorted = values.to_vec();
    sorted.sort_by(f64::total_cmp);
    (sorted[(sorted.len() - 1) / 2] + sorted[sorted.len() / 2]) / 2.0
}

#[test]
#[ignore = "needs a D3D12 SM 6.6 adapter"]
fn half_fma_direct_probe() {
    let mode = std::env::var("FMA_MODE").unwrap_or_else(|_| "all".into());
    let out = std::env::var("FMA_OUTPUT").unwrap_or_else(|_| "fma-out".into());
    let out = Path::new(&out);
    std::fs::create_dir_all(out).unwrap();

    let _guard = super::super::super::host::GPU_TEST_LOCK.lock().unwrap();
    let host = device(false).expect("hardware D3D12 device");
    let adapter = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        factory.EnumAdapterByLuid::<IDXGIAdapter1>(host.device.GetAdapterLuid()).unwrap().GetDesc1().unwrap()
    };
    let end = adapter.Description.iter().position(|c| *c == 0).unwrap_or(adapter.Description.len());
    println!("adapter={:?} vendor={:04x} device={:04x}",
        String::from_utf16_lossy(&adapter.Description[..end]), adapter.VendorId, adapter.DeviceId);
    let expected = std::env::var("FMA_EXPECT_VENDOR").unwrap_or_else(|_| "10de".into());
    assert_eq!(adapter.VendorId, u32::from_str_radix(&expected, 16).unwrap(), "unexpected adapter");
    super::super::super::set_host_nvidia(adapter.VendorId == 0x10de);
    let mut waves = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
    unsafe {
        host.device.CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS1,
            (&raw mut waves).cast(), size_of_val(&waves) as u32).unwrap();
    }
    println!("host_wave_min={} host_wave_max={}", waves.WaveLaneCountMin, waves.WaveLaneCountMax);
    super::super::super::set_host_max_wave(waves.WaveLaneCountMax);
    println!("native_fp16={}", fma_enable_native_half(&host));

    if matches!(mode.as_str(), "all" | "check") {
        let file = std::env::var("FMA_CASES").unwrap_or_else(|_| "fma-cases.txt".into());
        let cases = read_cases(Path::new(&file));
        assert!(cases.len() >= 2, "expected a two-lane fixture");
        for wave64 in [false, true] {
            correctness(&host, &cases, out, wave64);
        }
    }
    if matches!(mode.as_str(), "all" | "timing") {
        for wave64 in [false, true] {
            for independent in [false, true] {
                let name = format!("wave{}-{}", if wave64 { 64 } else { 32 },
                    if independent { "independent" } else { "dependent" });
                let shader = timing_shader(wave64, independent);
                std::fs::write(out.join(format!("{name}.dxil")), &shader.dxil).unwrap();
                let (times, words) = measure(&host, &shader);
                std::fs::write(out.join(format!("{name}.bin")), words).unwrap();
                let lines = times.iter().map(|t| format!("{t:.6}\n")).collect::<String>();
                std::fs::write(out.join(format!("{name}.us")), lines).unwrap();
                println!("time {name}: median={:.2} us min={:.2} us max={:.2} us dxil={}",
                    median(&times), times.iter().copied().reduce(f64::min).unwrap(),
                    times.iter().copied().reduce(f64::max).unwrap(), shader.dxil.len());
            }
        }
    }
}

include!("compare_direct.rs");
