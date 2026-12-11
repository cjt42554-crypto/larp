// SPDX-License-Identifier: GPL-3.0-or-later
//! Timed point sampling of synthetic 2D textures through two production emitters.

use super::*;
use std::fmt::Write as _;
use std::mem::ManuallyDrop;
use std::path::PathBuf;
use std::time::{Duration, Instant};

const TAPS: [u32; 2] = [1, 4];
const SIZES: [(u32, u32); 2] = [(80, 48), (96, 56)];
const GROUPS: [u32; 2] = [4096, 256];
const THREADS: u32 = 64;
const LEVELS: u16 = 3;
const WARMUP_PAIRS: usize = 16;
const SAMPLE_PAIRS: usize = 64;

struct Adapter {
    vendor: u32,
    device: u32,
    wave: u32,
}

fn adapter() -> Adapter {
    match std::env::var("MIP_TIMING_GPU").unwrap().as_str() {
        "radeon" => Adapter { vendor: 0x1002, device: 0x13c0, wave: 64 },
        "nvidia" => Adapter { vendor: 0x10de, device: 0x2d59, wave: 32 },
        gpu => panic!("unknown target GPU {gpu}"),
    }
}

fn env_path(name: &str) -> PathBuf {
    PathBuf::from(std::env::var_os(name).unwrap_or_else(|| panic!("missing {name}")))
}

fn shader(target: &Adapter, taps: u32) -> HostShader {
    let _limit = VIEW_LIMIT_LOCK.read().unwrap_or_else(|error| error.into_inner());
    crate::emit::set_host_nvidia(target.vendor == 0x10de);
    crate::emit::set_host_max_wave(target.wave);
    use crate::emit::by_hash::{Lowering, set_test_lowering};
    set_test_lowering(Some(Lowering { rounded_points: true, ..Lowering::default() }));
    let code = env_path("MIP_TIMING_GUEST").join(format!("tap{taps}-wave{}.gcn", target.wave));
    let native = NativeProgram {
        stage: HwStage::Cs,
        wave64: target.wave == 64,
        vgprs: 20,
        layout: vec![
            RootParam { root: RootType::Constants, table_offset_dwords: 0, sgprs: 4, base_register: 0, user_data: 0, slot: 0 },
            RootParam { root: RootType::Table, table_offset_dwords: 0, sgprs: 1, base_register: 0, user_data: 4, slot: 1 },
            RootParam { root: RootType::ResourceHeap, table_offset_dwords: 0, sgprs: 1, base_register: 0, user_data: 6, slot: 2 },
        ],
        used: vec![UsedResource { kind: ResourceType::Uav, root: RootType::Table, table_offset_dwords: 0, lower_bound: 0, stride: 0, dwords: 4, user_data: 4, slot: 1 }],
        io: StageIo::Cs(ComputeIo { rsrc2: 8 << 1 | 1 << 7, threads: [THREADS, 1, 1] }),
        code: std::fs::read(code).unwrap(),
    };
    let ir = ir::build(&native.code, native.wave64, native.vgprs).unwrap();
    let structured = structure::structure(&ir).unwrap();
    let bindings = resource::track(&ir, &native.layout, native.stage, Some(&structured)).unwrap();
    let io = io::raise(&ir, &native).unwrap();
    let container = crate::dxbc::Container { digest: [0; 16], version: (0, 0), size: 0, parts: Vec::new(), raw: &[] };
    let shader = crate::emit::emit(&container, &native, &ir, &structured, &io, &bindings).unwrap();
    assert_eq!(shader.samplers, [[0x92, 0x20_0000, 1 << 26, 0x80]]);
    assert_eq!(shader.static_samplers.len(), 1);
    shader
}

#[test]
#[ignore = "emits the synthetic point-sampling fixture"]
fn emit_mip_timing() {
    let dir = env_path("MIP_TIMING_OUTPUT");
    let target = adapter();
    for taps in TAPS {
        let mut program = shader(&target, taps);
        std::fs::write(dir.join(format!("tap{taps}.dxil")), std::mem::take(&mut program.dxil)).unwrap();
        std::fs::write(dir.join(format!("tap{taps}.bindings")), format!("{program:#?}\n")).unwrap();
    }
}

fn verify_adapter(host: &Host, target: &Adapter) {
    // SAFETY: Query the adapter LUID and options of this live device.
    unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
        let desc = adapter.GetDesc1().unwrap();
        assert_eq!((desc.VendorId, desc.DeviceId), (target.vendor, target.device));
        assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
        let mut options = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
        host.device.CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS1, (&raw mut options).cast(), size_of_val(&options) as u32).unwrap();
        assert!(options.WaveLaneCountMin <= target.wave && target.wave <= options.WaveLaneCountMax);
        println!("adapter={:04x}:{:04x} flags={:#x} guest_wave={} available_waves={}..={}",
            target.vendor, target.device, desc.Flags, target.wave, options.WaveLaneCountMin, options.WaveLaneCountMax);
    }
}

fn value(level: u32, x: u32, y: u32) -> u32 {
    1 + level * (1 << 20) + y * 256 + x
}

fn source_texture(device: &ID3D12Device, list: &ID3D12GraphicsCommandList, width: u32, height: u32) -> (ID3D12Resource, Vec<ID3D12Resource>) {
    let desc = D3D12_RESOURCE_DESC {
        Dimension: D3D12_RESOURCE_DIMENSION_TEXTURE2D,
        Width: u64::from(2 * width),
        Height: 2 * height,
        DepthOrArraySize: 1,
        MipLevels: LEVELS,
        Format: DXGI_FORMAT_R32_FLOAT,
        SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
        ..Default::default()
    };
    let props = D3D12_HEAP_PROPERTIES { Type: D3D12_HEAP_TYPE_DEFAULT, ..Default::default() };
    // SAFETY: Uploads remain live until the submitted copy and dispatch commands finish.
    unsafe {
        let mut texture: Option<ID3D12Resource> = None;
        device.CreateCommittedResource(&props, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_COPY_DEST, None, &mut texture).unwrap();
        let texture = texture.unwrap();
        let mut uploads = Vec::new();
        for level in 0..u32::from(LEVELS) {
            let width = (2 * width) >> level;
            let height = (2 * height) >> level;
            let row_pitch = (4 * width).next_multiple_of(256);
            let upload = buffer(device, u64::from(row_pitch * height), D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
            let mut data = std::ptr::null_mut();
            upload.Map(0, None, Some(&mut data)).unwrap();
            for y in 0..height {
                let row = data.cast::<u8>().add((row_pitch * y) as usize).cast::<f32>();
                for x in 0..width {
                    row.add(x as usize).write(value(level, x, y) as f32);
                }
            }
            upload.Unmap(0, None);
            let src = D3D12_TEXTURE_COPY_LOCATION {
                pResource: std::mem::transmute_copy(&upload),
                Type: D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT,
                Anonymous: D3D12_TEXTURE_COPY_LOCATION_0 { PlacedFootprint: D3D12_PLACED_SUBRESOURCE_FOOTPRINT {
                    Offset: 0,
                    Footprint: D3D12_SUBRESOURCE_FOOTPRINT { Format: desc.Format, Width: width, Height: height, Depth: 1, RowPitch: row_pitch },
                } },
            };
            let dst = D3D12_TEXTURE_COPY_LOCATION {
                pResource: std::mem::transmute_copy(&texture),
                Type: D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX,
                Anonymous: D3D12_TEXTURE_COPY_LOCATION_0 { SubresourceIndex: level },
            };
            list.CopyTextureRegion(&dst, 0, 0, 0, &src, None);
            uploads.push(upload);
        }
        list.ResourceBarrier(&[transition(&texture, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE)]);
        (texture, uploads)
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

fn verify_words(words: &[u32], taps: u32, lanes: u32, variant: usize) -> u64 {
    let stride = if taps == 1 { 1 } else { 2 };
    let mut digest = 0xcbf29ce484222325u64;
    assert_eq!(words.len(), lanes as usize * stride);
    for (i, got) in words.chunks_exact(stride).enumerate() {
        let x = ((i as u32) & 63) + 1;
        let y = (((i as u32) >> 6) & 31) + 1;
        let expected = [(value(1, x, y) as f32).to_bits(), (value(1, x + 1, y + 1) as f32).to_bits()];
        assert_eq!(got, &expected[..stride], "taps {taps} variant {variant} lane {i}");
        for word in got {
            digest = (digest ^ u64::from(*word)).wrapping_mul(0x100000001b3);
        }
    }
    digest
}

struct Workload {
    taps: u32,
    width: u32,
    height: u32,
    groups: u32,
}

fn replay(host: &Host, programs: &[HostShader; 2], work: Workload, first: Option<usize>, rows: &mut String) {
    let Workload { taps, width, height, groups } = work;
    let device = &host.device;
    let [(root, biased), (_, center)] = programs.each_ref().map(|s| host.compute_pipeline(s).unwrap());
    let pipelines = [biased, center];
    let program = &programs[0];
    let lanes = groups * THREADS;
    let words = if taps == 1 { lanes } else { 2 * lanes };
    let bytes = u64::from(words) * 4;
    // SAFETY: All graphics objects remain live until completion and ranges fit their buffers.
    unsafe {
        let queue: ID3D12CommandQueue = device.CreateCommandQueue(&D3D12_COMMAND_QUEUE_DESC { Type: D3D12_COMMAND_LIST_TYPE_DIRECT, ..Default::default() }).unwrap();
        let allocator: ID3D12CommandAllocator = device.CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT).unwrap();
        let list: ID3D12GraphicsCommandList = device.CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, &allocator, None).unwrap();
        let (texture, _uploads) = source_texture(device, &list, width, height);
        let output = buffer(device, bytes, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        let sentinel = buffer(device, bytes, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
        let mut p = std::ptr::null_mut();
        sentinel.Map(0, None, Some(&mut p)).unwrap();
        std::ptr::write_bytes(p.cast::<u8>(), 0xa5, bytes as usize);
        sentinel.Unmap(0, None);
        let readback: [ID3D12Resource; 2] = std::array::from_fn(|_| buffer(device, bytes, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST));
        let heap: ID3D12DescriptorHeap = device.CreateDescriptorHeap(&D3D12_DESCRIPTOR_HEAP_DESC {
            Type: D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV, NumDescriptors: 2, Flags: D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE, NodeMask: 0,
        }).unwrap();
        let cpu = heap.GetCPUDescriptorHandleForHeapStart();
        let step = device.GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV) as usize;
        let raw = D3D12_UNORDERED_ACCESS_VIEW_DESC {
            Format: DXGI_FORMAT_R32_TYPELESS,
            ViewDimension: D3D12_UAV_DIMENSION_BUFFER,
            Anonymous: D3D12_UNORDERED_ACCESS_VIEW_DESC_0 { Buffer: D3D12_BUFFER_UAV { FirstElement: 0, NumElements: words, Flags: D3D12_BUFFER_UAV_FLAG_RAW, ..Default::default() } },
        };
        device.CreateUnorderedAccessView(&output, None, Some(&raw), cpu);
        device.CreateShaderResourceView(&texture, None, D3D12_CPU_DESCRIPTOR_HANDLE { ptr: cpu.ptr + step });
        list.SetDescriptorHeaps(&[Some(heap.clone())]);
        list.SetComputeRootSignature(&root);

        assert!(program.root_uavs.is_empty());
        let mut views: Vec<_> = program.root_cbvs.iter().map(|&s| (s, 0)).chain(program.root_srvs.iter().map(|&s| (s, 1))).collect();
        views.sort_unstable();
        views.dedup();
        let zeros = buffer(device, 1 << 16, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
        zeros.Map(0, None, Some(&mut p)).unwrap();
        std::ptr::write_bytes(p.cast::<u8>(), 0, 1 << 16);
        zeros.Unmap(0, None);
        for (idx, &(_, kind)) in views.iter().enumerate() {
            if kind == 0 {
                list.SetComputeRootConstantBufferView(1 + idx as u32, zeros.GetGPUVirtualAddress());
            } else {
                list.SetComputeRootShaderResourceView(1 + idx as u32, zeros.GetGPUVirtualAddress());
            }
        }
        let inputs = [(1.0 / width as f32).to_bits(), (1.0 / height as f32).to_bits(), 1.25f32.to_bits(), 32];
        let mut data = vec![0; program.user_data_dwords() as usize];
        for u in &program.user_data {
            data[u.index as usize] = match (u.root, u.slot) {
                (RootType::Constants, 0) => inputs[u.dword as usize],
                (RootType::Table, 1) | (RootType::ResourceHeap, 2)
                    | (RootType::Other(crate::emit::USER_ZERO | crate::emit::USER_GROUP_BASE), 0) => 0,
                key => panic!("unexpected binding {key:?}"),
            };
        }
        list.SetComputeRoot32BitConstants(0, data.len() as u32, data.as_ptr().cast(), 0);

        let samples = first.map(|first| {
            let count = ((WARMUP_PAIRS + SAMPLE_PAIRS) * 4) as u32;
            let mut queries = None::<ID3D12QueryHeap>;
            device.CreateQueryHeap(&D3D12_QUERY_HEAP_DESC { Type: D3D12_QUERY_HEAP_TYPE_TIMESTAMP, Count: count, NodeMask: 0 }, &mut queries).unwrap();
            let queries = queries.unwrap();
            let stamps = buffer(device, u64::from(count) * 8, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST);
            let barrier = D3D12_RESOURCE_BARRIER {
                Type: D3D12_RESOURCE_BARRIER_TYPE_UAV,
                Flags: D3D12_RESOURCE_BARRIER_FLAG_NONE,
                Anonymous: D3D12_RESOURCE_BARRIER_0 { UAV: ManuallyDrop::new(D3D12_RESOURCE_UAV_BARRIER { pResource: std::mem::transmute_copy(&output) }) },
            };
            for pair in 0..WARMUP_PAIRS + SAMPLE_PAIRS {
                let head = (pair + first) % 2;
                for (slot, variant) in [head, 1 - head].into_iter().enumerate() {
                    let tick = (pair * 4 + slot * 2) as u32;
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
        for (pipeline, back) in pipelines.iter().zip(&readback) {
            list.ResourceBarrier(&[transition(&output, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_DEST)]);
            list.CopyBufferRegion(&output, 0, &sentinel, 0, bytes);
            list.ResourceBarrier(&[transition(&output, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_UNORDERED_ACCESS)]);
            list.SetPipelineState(pipeline);
            list.Dispatch(groups, 1, 1);
            list.ResourceBarrier(&[transition(&output, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_SOURCE)]);
            list.CopyBufferRegion(back, 0, &output, 0, bytes);
            list.ResourceBarrier(&[transition(&output, D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS)]);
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
        let digests: [u64; 2] = std::array::from_fn(|variant| {
            let result = read_buffer::<u32>(&readback[variant], words as usize);
            verify_words(&result, taps, lanes, variant)
        });
        assert_eq!(digests[0], digests[1]);
        println!("readback width={width} height={height} taps={taps} groups={groups} words_per_variant={words} hash={:016x}", digests[0]);
        if let Some((_queries, stamps, count, first)) = samples {
            let frequency = queue.GetTimestampFrequency().unwrap();
            assert!(frequency > 0);
            let ticks = read_buffer::<u64>(&stamps, count as usize);
            for (pair, q) in ticks.chunks_exact(4).enumerate().skip(WARMUP_PAIRS) {
                assert!(q[0] < q[1] && q[1] <= q[2] && q[2] < q[3], "unexpected timestamp order {q:?}");
                let (head, tail) = (q[1] - q[0], q[3] - q[2]);
                let (order, a, b) = if (pair + first) % 2 == 0 { ("AB", head, tail) } else { ("BA", tail, head) };
                writeln!(rows, "{width}\t{height}\t{taps}\t{groups}\t{first}\t{}\t{order}\t{frequency}\t{a}\t{b}", pair - WARMUP_PAIRS).unwrap();
            }
        }
    }
}

#[test]
#[ignore = "replays both emitted shaders on a specified hardware D3D12 adapter"]
fn check_or_time_mip_pairs() {
    let target = adapter();
    let host = device(false).unwrap();
    verify_adapter(&host, &target);
    let dir = env_path("MIP_TIMING_OUTPUT");
    let mut rows = String::from("width\theight\ttaps\tgroups\tpass\tpair\torder\thz\tbiased_ticks\tcenter_ticks\n");
    let time = std::env::var_os("MIP_TIMING_MEASURE").is_some();
    let rounds: &[Option<usize>] = if time { &[Some(0), Some(1)] } else { &[None] };
    for &first in rounds {
        for taps in TAPS {
            let template = shader(&target, taps);
            let programs = ["biased", "center"].map(|variant| {
                let mut program = template.clone();
                program.dxil.clear();
                let stem = dir.join(variant).join(format!("tap{taps}"));
                assert_eq!(format!("{program:#?}\n"), std::fs::read_to_string(stem.with_extension("bindings")).unwrap());
                program.dxil = std::fs::read(stem.with_extension("dxil")).unwrap();
                program
            });
            for (width, height) in SIZES {
                for groups in GROUPS {
                    replay(&host, &programs, Workload { taps, width, height, groups }, first, &mut rows);
                }
            }
        }
    }
    if time {
        std::fs::write(dir.join("pairs.tsv"), rows).unwrap();
    }
}
