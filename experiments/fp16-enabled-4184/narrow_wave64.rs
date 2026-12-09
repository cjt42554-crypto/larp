// SPDX-License-Identifier: GPL-3.0-or-later
//! Replay the #3825 conversion cases in a lane-indexed wave64 D3D12 dispatch.
//! This module is added to `emit::buffer_tests::gpu` in an isolated checkout.

use super::*;
use std::path::Path;

const LANES: usize = 64;
const ROW_BYTES: u64 = (LANES * size_of::<u32>()) as u64;
const SENTINEL: u32 = 0x5a3c_a5c3;

fn vop2(op: u8, dst: u8, a: u16, b: u8) -> u32 {
    u32::from(op) << 25 | u32::from(dst) << 17 | u32::from(b) << 9 | u32::from(a)
}

fn vop3(op: u16, dst: u8, a: u16, b: u16, c: u16) -> [u32; 2] {
    [
        0x35 << 26 | u32::from(op) << 16 | u32::from(dst),
        u32::from(a) | u32::from(b) << 9 | u32::from(c) << 18,
    ]
}

fn build_wave_shader(narrow: bool) -> HostShader {
    let mut code = vec![s_mov_b32(5, 128)]; // Extend the table pointer with a zero high dword.
    code.extend(s_load_dwordx4(8, 4));
    code.extend(vop3(0x365, 5, 193, 128, 128)); // v5 = mbcnt_lo(-1, 0).
    code.extend(vop3(0x366, 5, 193, vgpr(5), 128)); // v5 = mbcnt_hi(-1, v5).

    if narrow {
        // Even lanes convert the first word; odd lanes OR in its sign bit.
        // Across both parities this is the authored test's complete input set.
        code.push(vop1(1, 1, sgpr(0)));
        code.push(vop2(0x1b, 6, 129, 5)); // v6 = v5 & 1.
        code.push(vop2(0x1a, 6, 159, 6)); // v6 <<= 31.
        code.push(vop2(0x1c, 1, vgpr(6), 1)); // v1 |= v6.
        code.push(vop1(1, 0, 128)); // Initialise the scalar destination's high half.
        code.push(vop1(0x0a, 0, vgpr(1))); // v_cvt_f16_f32.
    } else {
        code.push(vop1(1, 0, vgpr(5))); // Witness the complete physical wave.
    }

    code.push(vop2(0x1a, 7, 130, 5)); // Byte offset v7 = v5 * 4.
    let mut store = mubuf(0x1c, 0, 7, 8, false, 0);
    store[0] |= 1 << 12; // OFFEN: this lane's offset supplies the byte address.
    code.extend(store);
    code.push(S_ENDPGM);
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
            threads: [LANES as u32, 1, 1],
        }),
        code: code.iter().flat_map(|word| word.to_le_bytes()).collect(),
    };
    let p = ir::build(&native.code, native.wave64, native.vgprs).expect("build GFX10 IR");
    let st = structure::structure(&p).expect("structure GFX10 IR");
    let res =
        resource::track(&p, &native.layout, native.stage, Some(&st)).expect("track resources");
    let io = io::raise(&p, &native).expect("raise compute inputs and outputs");
    let container = crate::dxbc::Container {
        digest: [0; 16],
        version: (0, 0),
        size: 0,
        parts: Vec::new(),
        raw: &[],
    };
    super::super::super::emit(&container, &native, &p, &st, &io, &res)
        .expect("emit production DXIL")
}

fn upload_fill(device: &ID3D12Device, bytes: u64, value: u32) -> ID3D12Resource {
    let upload = buffer(
        device,
        bytes,
        D3D12_HEAP_TYPE_UPLOAD,
        D3D12_RESOURCE_STATE_GENERIC_READ,
    );
    // SAFETY: The full upload is allocated, mapped for writing, then unmapped before GPU use.
    unsafe {
        let mut ptr = std::ptr::null_mut();
        upload.Map(0, None, Some(&mut ptr)).expect("map upload");
        std::slice::from_raw_parts_mut(ptr.cast::<u32>(), (bytes / 4) as usize).fill(value);
        upload.Unmap(0, None);
    }
    upload
}

fn dispatch_cases(
    host: &Host,
    shader: &HostShader,
    pso: &ID3D12PipelineState,
    root: &ID3D12RootSignature,
    inputs: &[[u32; 4]],
) -> Vec<u32> {
    let device = &host.device;
    let target = buffer(
        device,
        ROW_BYTES,
        D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_COPY_DEST,
    );
    let readback = buffer(
        device,
        ROW_BYTES * inputs.len() as u64,
        D3D12_HEAP_TYPE_READBACK,
        D3D12_RESOURCE_STATE_COPY_DEST,
    );
    let sentinel = upload_fill(device, ROW_BYTES, SENTINEL);
    let zeros = upload_fill(device, 1 << 16, 0);
    assert!(
        shader.root_uavs.is_empty(),
        "expected the table UAV through the descriptor heap"
    );

    // SAFETY: D3D12 calls use valid setup and all resources outlive the fenced dispatch.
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
                    FirstElement: 0,
                    NumElements: LANES as u32,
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
        list.SetComputeRootSignature(root);
        list.SetPipelineState(pso);

        let mut views: Vec<(u8, bool)> = shader
            .root_cbvs
            .iter()
            .map(|&slot| (slot, false))
            .chain(shader.root_srvs.iter().map(|&slot| (slot, true)))
            .collect();
        views.sort_unstable();
        views.dedup();
        let zero_va = zeros.GetGPUVirtualAddress();
        for (i, &(_, srv)) in views.iter().enumerate() {
            let param = (i + 1) as u32;
            if srv {
                list.SetComputeRootShaderResourceView(param, zero_va);
            } else {
                list.SetComputeRootConstantBufferView(param, zero_va);
            }
        }

        let mut user = vec![0u32; shader.user_data_dwords().max(1) as usize];
        for (i, input) in inputs.iter().enumerate() {
            for u in &shader.user_data {
                user[u.index as usize] = match (u.root, u.slot) {
                    (RootType::Constants, 0) => input[u.dword as usize],
                    (RootType::Table, 1) | (RootType::Other(crate::emit::USER_ZERO), 0) => 0,
                    other => panic!("unexpected user data {other:?}"),
                };
            }
            list.CopyBufferRegion(&target, 0, &sentinel, 0, ROW_BYTES);
            list.ResourceBarrier(&[transition(
                &target,
                D3D12_RESOURCE_STATE_COPY_DEST,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
            )]);
            list.SetComputeRoot32BitConstants(0, user.len() as u32, user.as_ptr().cast(), 0);
            list.Dispatch(1, 1, 1);
            list.ResourceBarrier(&[transition(
                &target,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                D3D12_RESOURCE_STATE_COPY_SOURCE,
            )]);
            list.CopyBufferRegion(&readback, ROW_BYTES * i as u64, &target, 0, ROW_BYTES);
            list.ResourceBarrier(&[transition(
                &target,
                D3D12_RESOURCE_STATE_COPY_SOURCE,
                D3D12_RESOURCE_STATE_COPY_DEST,
            )]);
        }
        list.Close().unwrap();
        queue.ExecuteCommandLists(&[Some(list.cast().unwrap())]);
        let fence: ID3D12Fence = device.CreateFence(0, D3D12_FENCE_FLAG_NONE).unwrap();
        queue.Signal(&fence, 1).unwrap();
        let start = std::time::Instant::now();
        while fence.GetCompletedValue() < 1 {
            device.GetDeviceRemovedReason().expect("device removed");
            assert!(
                start.elapsed().as_secs() < 60,
                "wave64 dispatches did not complete"
            );
            std::thread::yield_now();
        }
        let mut ptr = std::ptr::null_mut();
        readback
            .Map(0, None, Some(&mut ptr))
            .expect("map GPU readback");
        let results = std::slice::from_raw_parts(ptr.cast::<u32>(), LANES * inputs.len()).to_vec();
        readback.Unmap(0, None);
        results
    }
}

fn collect(
    host: &Host,
    shader: &HostShader,
    inputs: &[[u32; 4]],
    dir: &Path,
    label: &str,
) -> Vec<u32> {
    std::fs::write(dir.join(format!("{label}.dxil")), &shader.dxil).expect("save DXIL");
    let (root, pso) = host
        .compute_pipeline(shader)
        .expect("wave64 D3D12 compute pipeline");
    let result: Vec<u32> = inputs
        .chunks(256)
        .flat_map(|chunk| dispatch_cases(host, shader, &pso, &root, chunk))
        .collect();
    assert_eq!(result.len(), inputs.len() * LANES);
    assert!(
        result.iter().all(|&word| word != SENTINEL),
        "wave64 had an unwritten or invalid output in {label}"
    );
    let raw: Vec<_> = result.iter().flat_map(|word| word.to_le_bytes()).collect();
    std::fs::write(dir.join(format!("{label}.bin")), raw).expect("save GPU readback");
    result
}

#[test]
fn narrowing_runs_at_physical_wave64() {
    let out = std::env::var_os("WAVE64_OUTPUT").expect("WAVE64_OUTPUT path");
    let out = Path::new(&out);
    std::fs::create_dir_all(out).expect("create output directory");

    let _guard = super::super::super::host::GPU_TEST_LOCK.lock().unwrap();
    let host = device(false).expect("SM 6.6 device");
    let luid = unsafe { host.device.GetAdapterLuid() };
    let adapter = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        factory
            .EnumAdapterByLuid::<IDXGIAdapter1>(luid)
            .unwrap()
            .GetDesc1()
            .unwrap()
    };
    let end = adapter
        .Description
        .iter()
        .position(|&c| c == 0)
        .unwrap_or(adapter.Description.len());
    println!(
        "device={:?} pci={:04x}:{:04x} flags={:#x} luid={:08x}:{:08x}",
        String::from_utf16_lossy(&adapter.Description[..end]),
        adapter.VendorId,
        adapter.DeviceId,
        adapter.Flags,
        luid.HighPart as u32,
        luid.LowPart
    );
    assert_eq!(adapter.Flags & 2, 0, "software adapter");
    assert_eq!(adapter.VendorId, 0x1002, "expected physical AMD Radeon");
    if let Ok(expected) = std::env::var("WAVE64_PCI_DEVICE") {
        assert_eq!(
            adapter.DeviceId,
            u32::from_str_radix(&expected, 16).unwrap()
        );
    }
    let mut waves = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
    unsafe {
        host.device
            .CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS1,
                (&raw mut waves).cast(),
                size_of_val(&waves) as u32,
            )
            .unwrap();
    }
    println!(
        "dxgi_wave_ops={} wave_min={} wave_max={}",
        waves.WaveOps.as_bool(),
        waves.WaveLaneCountMin,
        waves.WaveLaneCountMax
    );
    assert!(
        waves.WaveOps.as_bool() && waves.WaveLaneCountMin <= 64 && waves.WaveLaneCountMax >= 64
    );
    super::super::super::set_host_nvidia(false);
    super::super::super::set_host_max_wave(waves.WaveLaneCountMax);

    let lane_control = collect(
        &host,
        &build_wave_shader(false),
        &[[0; 4]],
        out,
        "lane-control",
    );
    assert!(lane_control.into_iter().eq(0..LANES as u32));
    println!("lane-control read back 0..63 in order");
    let mut inputs = vec![
        0x0000_0000,
        0x0000_0001,
        0x007F_FFFF,
        0x0080_0000,
        0x3300_0000,
        0x3300_0001,
        0x3380_0000,
        0x387F_E000,
        0x387F_F000,
        0x3880_0000,
        0x3F80_0000,
        0x477F_E000,
        0x477F_EFFF,
        0x477F_F000,
        0x4780_0000,
        0x7F7F_FFFF,
        0x7F80_0000,
        0x7F80_0001,
        0x7FC0_0000,
        0x7FBF_E000,
        0x7FFF_FFFF,
        0x7FA0_2000,
    ];
    for h in (0u32..0x7C00).step_by(37).chain([0x3FF, 0x400, 0x7BFF]) {
        // The f32 value of half h and the tie above it, with their f32 neighbours.
        let v = if h < 0x400 {
            (h as f32 * 2f32.powi(-24)).to_bits()
        } else {
            (h & 0x3FF | 0x400) << 13 & 0x7F_FFFF | ((h >> 10) + 112) << 23
        };
        let tie = ((f32::from_bits(v) as f64 + 2f64.powi(((h >> 10).max(1) as i32) - 25)) as f32)
            .to_bits();
        for b in [v, tie] {
            inputs.extend([b.wrapping_sub(1), b, b + 1]);
        }
    }
    let cases: Vec<_> = inputs.iter().map(|&x| [x, 0, 0, 0]).collect();
    let results = collect(&host, &build_wave_shader(true), &cases, out, "narrowing");
    for (case, lanes) in inputs.iter().zip(results.chunks_exact(LANES)) {
        for (lane, &actual) in lanes.iter().enumerate() {
            let input = case | ((lane & 1) as u32) << 31;
            let expected = crate::emit::lower::f16_bits_rne_model(input, false);
            assert_eq!(actual, expected, "lane {lane} input {input:08x}");
        }
    }
    let strings: Vec<_> = inputs.iter().map(|word| format!("{word:08x}")).collect();
    std::fs::write(out.join("inputs.txt"), strings.join("\n") + "\n").unwrap();
    println!(
        "wave64 narrowing matched all {} readbacks from {} signed f32 input words",
        results.len(),
        inputs.len() * 2
    );
}
