// SPDX-License-Identifier: GPL-3.0-or-later
//! Hardware D3D12 timestamp pairs for a synthetic GFX10 pack workload.

use super::*;
use std::fmt::Write as _;
use std::mem::ManuallyDrop;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

const THREADS: u32 = 64;
const GROUPS: [u32; 2] = [4096, 256];
const LANE_CASES: usize = 1024;
const WARMUPS: usize = 16;
const SAMPLES: usize = 64;

struct Adapter {
    pci: (u32, u32),
    wave: u32,
}

impl Adapter {
    fn selected() -> Self {
        match std::env::var("RTZ_BENCH_GPU").unwrap().as_str() {
            "nvidia" => Self { pci: (0x10de, 0x2d59), wave: 32 },
            "radeon" => Self { pci: (0x1002, 0x13c0), wave: 64 },
            kind => panic!("unknown GPU {kind}"),
        }
    }

    fn configure(&self) {
        crate::emit::set_host_nvidia(self.pci.0 == 0x10de);
        crate::emit::set_host_max_wave(self.wave);
    }
}

fn path(name: &str) -> PathBuf {
    PathBuf::from(std::env::var_os(name).unwrap_or_else(|| panic!("set {name}")))
}

fn role() -> String {
    let name = std::env::var("RTZ_BENCH_ROLE").unwrap();
    assert!(matches!(name.as_str(), "integer" | "corrected" | "scaled"));
    name
}

fn translate(target: &Adapter) -> HostShader {
    let native = NativeProgram {
        stage: HwStage::Cs,
        wave64: target.wave == 64,
        vgprs: 16,
        layout: vec![
            RootParam {
                root: RootType::Constants, table_offset_dwords: 0, sgprs: 4,
                base_register: 0, user_data: 0, slot: 0,
            },
            RootParam {
                root: RootType::Table, table_offset_dwords: 0, sgprs: 1,
                base_register: 0, user_data: 4, slot: 1,
            },
        ],
        used: vec![UsedResource {
            kind: ResourceType::Uav, root: RootType::Table, table_offset_dwords: 0,
            lower_bound: 0, stride: 0, dwords: 4, user_data: 4, slot: 1,
        }],
        io: StageIo::Cs(ComputeIo { rsrc2: 5 << 1 | 1 << 7, threads: [THREADS, 1, 1] }),
        code: std::fs::read(path("RTZ_BENCH_GUEST").join("packed.gcn")).unwrap(),
    };
    let p = ir::build(&native.code, native.wave64, native.vgprs).unwrap();
    let structure = structure::structure(&p).unwrap();
    let resources = resource::track(&p, &native.layout, native.stage, Some(&structure)).unwrap();
    let io = io::raise(&p, &native).unwrap();
    let container = crate::dxbc::Container {
        digest: [0; 16], version: (0, 0), size: 0, parts: Vec::new(), raw: &[],
    };
    crate::emit::emit(&container, &native, &p, &structure, &io, &resources).unwrap()
}

fn bindings(mut shader: HostShader) -> String {
    shader.dxil.clear();
    format!("{shader:#?}\n")
}

#[test]
#[ignore = "emits production DXIL for the selected adapter policy without opening a GPU"]
fn emit_rtz_timing() {
    let target = Adapter::selected();
    let role = role();
    target.configure();
    let active = lower::f16_rtz_native();
    assert_eq!(active, role == "corrected" && target.pci.0 == 0x10de);
    let shader = translate(&target);
    let out = path("RTZ_BENCH_OUTPUT");
    std::fs::write(out.join("packed.dxil"), &shader.dxil).unwrap();
    std::fs::write(out.join("packed.bindings"), bindings(shader)).unwrap();
    println!("EMIT role={role} nvidia={} native_rtz={active}", crate::emit::host_nvidia());
}

fn verify_adapter(host: &Host, target: &Adapter) {
    // SAFETY: Query the adapter LUID and properties of a live physical device.
    unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
        let desc = adapter.GetDesc1().unwrap();
        assert_eq!((desc.VendorId, desc.DeviceId), target.pci);
        assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
        let mut wave = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
        host.device.CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS1, (&raw mut wave).cast(), size_of_val(&wave) as u32).unwrap();
        assert!(wave.WaveLaneCountMin <= target.wave && target.wave <= wave.WaveLaneCountMax);
        println!("DEVICE {:04x}:{:04x} flags={:#x} wave={} available={}..={}",
            desc.VendorId, desc.DeviceId, desc.Flags, target.wave, wave.WaveLaneCountMin, wave.WaveLaneCountMax);
    }
}

fn read_buffer<T: Copy>(resource: &ID3D12Resource, count: usize) -> Vec<T> {
    let range = D3D12_RANGE { Begin: 0, End: count * size_of::<T>() };
    let mut ptr = std::ptr::null_mut();
    // SAFETY: The fence has completed and the readback buffer has room for these values.
    unsafe {
        resource.Map(0, Some(&range), Some(&mut ptr)).unwrap();
        let out = std::slice::from_raw_parts(ptr.cast::<T>(), count).to_vec();
        resource.Unmap(0, Some(&D3D12_RANGE { Begin: 0, End: 0 }));
        out
    }
}

fn upload(device: &ID3D12Device, bytes: u64, byte: u8) -> ID3D12Resource {
    let buf = buffer(device, bytes, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
    let mut ptr = std::ptr::null_mut();
    // SAFETY: The upload allocation is writable and has the requested size.
    unsafe {
        buf.Map(0, None, Some(&mut ptr)).unwrap();
        std::ptr::write_bytes(ptr.cast::<u8>(), byte, bytes as usize);
        buf.Unmap(0, None);
    }
    buf
}

fn records(file: &Path) -> Vec<[u32; 4]> {
    let bytes = std::fs::read(file).unwrap();
    assert_eq!(bytes.len() % 16, 0);
    bytes.chunks_exact(16).map(|entry| {
        std::array::from_fn(|i| u32::from_le_bytes(entry[i * 4..(i + 1) * 4].try_into().unwrap()))
    }).collect()
}

fn replay(
    host: &Host,
    shaders: &[HostShader; 2],
    groups: u32,
    inputs: [u32; 4],
    expected: &[[u32; 4]],
    first: Option<usize>,
    rows: &mut String,
) {
    let device = &host.device;
    let [(root, a), (_, b)] = shaders.each_ref().map(|shader| host.compute_pipeline(shader).unwrap());
    let pipelines = [a, b];
    let program = &shaders[0];
    let lanes = groups * THREADS;
    let bytes = u64::from(lanes) * 16;
    // SAFETY: All graphics objects remain live until the fence and every copy is in bounds.
    unsafe {
        let queue: ID3D12CommandQueue = device.CreateCommandQueue(&D3D12_COMMAND_QUEUE_DESC {
            Type: D3D12_COMMAND_LIST_TYPE_DIRECT, ..Default::default()
        }).unwrap();
        let allocator: ID3D12CommandAllocator = device.CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT).unwrap();
        let list: ID3D12GraphicsCommandList = device.CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, &allocator, None).unwrap();
        let target = buffer(device, bytes, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        let back: [ID3D12Resource; 2] = std::array::from_fn(|_| {
            buffer(device, bytes, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST)
        });
        let zeros = upload(device, 1 << 16, 0);
        let sentinel = upload(device, bytes, 0xa5);
        let heap: ID3D12DescriptorHeap = device.CreateDescriptorHeap(&D3D12_DESCRIPTOR_HEAP_DESC {
            Type: D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV, NumDescriptors: 1,
            Flags: D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE, NodeMask: 0,
        }).unwrap();
        let uav = D3D12_UNORDERED_ACCESS_VIEW_DESC {
            Format: DXGI_FORMAT_R32_TYPELESS,
            ViewDimension: D3D12_UAV_DIMENSION_BUFFER,
            Anonymous: D3D12_UNORDERED_ACCESS_VIEW_DESC_0 { Buffer: D3D12_BUFFER_UAV {
                FirstElement: 0, NumElements: lanes * 4, Flags: D3D12_BUFFER_UAV_FLAG_RAW, ..Default::default()
            } },
        };
        device.CreateUnorderedAccessView(&target, None, Some(&uav), heap.GetCPUDescriptorHandleForHeapStart());
        list.SetDescriptorHeaps(&[Some(heap.clone())]);
        list.SetComputeRootSignature(&root);

        assert!(program.root_uavs.is_empty());
        let mut views: Vec<_> = program.root_cbvs.iter().map(|&slot| (slot, 0))
            .chain(program.root_srvs.iter().map(|&slot| (slot, 1))).collect();
        views.sort_unstable();
        views.dedup();
        for (i, &(_, kind)) in views.iter().enumerate() {
            let param = 1 + i as u32;
            let address = zeros.GetGPUVirtualAddress();
            if kind == 0 {
                list.SetComputeRootConstantBufferView(param, address);
            } else {
                list.SetComputeRootShaderResourceView(param, address);
            }
        }
        let mut data = vec![0; program.user_data_dwords() as usize];
        for u in &program.user_data {
            data[u.index as usize] = match (u.root, u.slot) {
                (RootType::Constants, 0) => inputs[u.dword as usize],
                (RootType::Table, 1)
                    | (RootType::Other(crate::emit::USER_ZERO | crate::emit::USER_GROUP_BASE), 0) => 0,
                pair => panic!("unexpected binding {pair:?}"),
            };
        }
        list.SetComputeRoot32BitConstants(0, data.len() as u32, data.as_ptr().cast(), 0);

        let samples = first.map(|first| {
            let count = ((WARMUPS + SAMPLES) * 4) as u32;
            let mut queries = None::<ID3D12QueryHeap>;
            device.CreateQueryHeap(&D3D12_QUERY_HEAP_DESC {
                Type: D3D12_QUERY_HEAP_TYPE_TIMESTAMP, Count: count, NodeMask: 0,
            }, &mut queries).unwrap();
            let queries = queries.unwrap();
            let stamps = buffer(device, u64::from(count) * 8, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
            let barrier = D3D12_RESOURCE_BARRIER {
                Type: D3D12_RESOURCE_BARRIER_TYPE_UAV,
                Flags: D3D12_RESOURCE_BARRIER_FLAG_NONE,
                Anonymous: D3D12_RESOURCE_BARRIER_0 {
                    UAV: ManuallyDrop::new(D3D12_RESOURCE_UAV_BARRIER { pResource: std::mem::transmute_copy(&target) }),
                },
            };
            for pair in 0..WARMUPS + SAMPLES {
                let head = (pair + first) % 2;
                for (slot, variant) in [head, 1 - head].into_iter().enumerate() {
                    let tick = (4 * pair + 2 * slot) as u32;
                    list.SetPipelineState(&pipelines[variant]);
                    list.EndQuery(&queries, D3D12_QUERY_TYPE_TIMESTAMP, tick);
                    list.Dispatch(groups, 1, 1);
                    list.EndQuery(&queries, D3D12_QUERY_TYPE_TIMESTAMP, tick + 1);
                    list.ResourceBarrier(std::slice::from_ref(&barrier));
                }
            }
            list.ResolveQueryData(&queries, D3D12_QUERY_TYPE_TIMESTAMP, 0, count, &stamps, 0);
            (queries, stamps, count, first)
        });

        for (pipeline, output) in pipelines.iter().zip(&back) {
            list.ResourceBarrier(&[transition(&target, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_DEST)]);
            list.CopyBufferRegion(&target, 0, &sentinel, 0, bytes);
            list.ResourceBarrier(&[transition(&target, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_UNORDERED_ACCESS)]);
            list.SetPipelineState(pipeline);
            list.Dispatch(groups, 1, 1);
            list.ResourceBarrier(&[transition(&target, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_SOURCE)]);
            list.CopyBufferRegion(output, 0, &target, 0, bytes);
            list.ResourceBarrier(&[transition(&target, D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS)]);
        }
        list.Close().unwrap();
        queue.ExecuteCommandLists(&[Some(list.cast().unwrap())]);
        let fence: ID3D12Fence = device.CreateFence(0, D3D12_FENCE_FLAG_NONE).unwrap();
        queue.Signal(&fence, 1).unwrap();
        let start = Instant::now();
        while fence.GetCompletedValue() < 1 {
            device.GetDeviceRemovedReason().expect("device removed");
            assert!(start.elapsed() < Duration::from_secs(15), "dispatch stalled");
            std::thread::sleep(Duration::from_millis(1));
        }
        device.GetDeviceRemovedReason().expect("device removed during readback");
        for (variant, output) in back.iter().enumerate() {
            let actual = read_buffer::<[u32; 4]>(output, lanes as usize);
            let mut digest = 0xcbf29ce484222325u64;
            for (i, words) in actual.into_iter().enumerate() {
                assert_eq!(words, expected[i % LANE_CASES], "variant {variant} lane {i}");
                for word in words {
                    digest = (digest ^ u64::from(word)).wrapping_mul(0x100000001b3);
                }
            }
            println!("READBACK groups={groups} lanes={lanes} variant={variant} checksum_words={} digest={digest:016x}", lanes * 4);
        }
        if let Some((_query_heap, stamps, count, first)) = samples {
            let hz = queue.GetTimestampFrequency().unwrap();
            assert!(hz > 0);
            let ticks = read_buffer::<u64>(&stamps, count as usize);
            for (pair, q) in ticks.chunks_exact(4).enumerate().skip(WARMUPS) {
                assert!(q[0] < q[1] && q[1] <= q[2] && q[2] < q[3]);
                let (head, tail) = (q[1] - q[0], q[3] - q[2]);
                let (order, a, b) = if (pair + first) % 2 == 0 { ("AB", head, tail) } else { ("BA", tail, head) };
                writeln!(rows, "{groups}\t{lanes}\t{first}\t{}\t{order}\t{hz}\t{a}\t{b}", pair - WARMUPS).unwrap();
            }
        }
    }
}

#[test]
#[ignore = "reads or times both production translations on the selected physical GPU"]
fn replay_rtz_timing() {
    let target = Adapter::selected();
    let host = device(false).expect("physical D3D12 device");
    verify_adapter(&host, &target);
    target.configure();
    assert!(!lower::f16_rtz_native(), "the readback harness uses the original binding layout");
    let template = translate(&target);
    let emit = path("RTZ_BENCH_EMIT");
    let candidate = role();
    assert_ne!(candidate, "integer");
    let shaders = ["integer", candidate.as_str()].map(|role| {
        let mut shader = template.clone();
        let source = emit.join(role);
        assert_eq!(bindings(shader.clone()), std::fs::read_to_string(source.join("packed.bindings")).unwrap());
        shader.dxil = std::fs::read(source.join("packed.dxil")).unwrap();
        shader
    });
    assert_eq!(template.dxil, shaders[0].dxil);
    assert_ne!(shaders[0].dxil, shaders[1].dxil);
    let guest = path("RTZ_BENCH_GUEST");
    let input: [[u32; 4]; 1] = records(&guest.join("input.bin")).try_into().unwrap();
    let expected = records(&guest.join("expected.bin"));
    assert_eq!(expected.len(), LANE_CASES);
    let measure = std::env::var_os("RTZ_BENCH_MEASURE").is_some();
    let first: &[Option<usize>] = if measure { &[Some(0), Some(1)] } else { &[None] };
    let mut rows = String::from("groups\tlanes\tpass\tpair\torder\thz\tinteger_ticks\tcandidate_ticks\n");
    for &start in first {
        for groups in GROUPS {
            replay(&host, &shaders, groups, input[0], &expected, start, &mut rows);
        }
    }
    if measure {
        std::fs::write(path("RTZ_BENCH_OUTPUT").join("pairs.tsv"), rows).unwrap();
    }
}
