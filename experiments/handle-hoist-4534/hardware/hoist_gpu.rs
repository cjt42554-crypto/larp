use super::*;
use std::fs;
use std::io::{BufWriter, Write};

const WORDS: usize = 512;
const HEAP_SLOTS: usize = 7;
const GROUPS: usize = 4;
const SENTINEL: u32 = 0xDEAD_4EED;
const CASES: [&str; 5] = [
    "diamond-uniform",
    "diamond-nonuniform",
    "loop-invariant",
    "loop-mixed",
    "tile8",
];

fn data(slot: usize, word: usize) -> u32 {
    (((slot + 1) as u32) << 20) | (13 * (word as u32 + 1))
}

fn expected(case: &str, wave: usize, uniform_slot: usize) -> Vec<u32> {
    if !case.starts_with("loop-") {
        return (0..wave)
            .map(|lane| {
                let slot = match case {
                    "diamond-nonuniform" => lane % 4,
                    "region-uniform" => lane % 2,
                    _ => uniform_slot,
                };
                let first = lane + (lane % 2);
                let taps = if case == "tile8" { 8 } else { 1 };
                (0..taps).map(|tap| data(slot, first + 2 * tap)).sum()
            })
            .collect();
    }
    let mut out = vec![SENTINEL; GROUPS * wave * 4];
    for group in 0..GROUPS {
        for lane in 0..wave {
            for trip in 0..group {
                let i = lane * 4 + trip;
                let mut value = data(uniform_slot, i);
                if case == "loop-mixed" {
                    value += (1..4).map(|tap| data(uniform_slot, i + tap)).sum::<u32>();
                    value += data(trip + 4, i) + data(lane % 4, i);
                }
                out[group * wave * 4 + i] = value;
            }
        }
    }
    out
}

fn compute_shader(dxil: Vec<u8>) -> HostShader {
    HostShader {
        stage: HwStage::Cs,
        dxil,
        user_data: Vec::new(),
        samplers: Vec::new(),
        static_samplers: Vec::new(),
        root_cbvs: vec![1],
        root_srvs: Vec::new(),
        root_uavs: vec![0],
        root_indexed_views: Vec::new(),
        half_views: Vec::new(),
        half_accesses: 0,
        lds_meetings: [0; 2],
        constant_reads: Vec::new(),
        slot_views: Vec::new(),
    }
}

fn upload(device: &ID3D12Device, words: &[u32]) -> ID3D12Resource {
    let bytes = (words.len() * size_of::<u32>()) as u64;
    let resource = buffer(
        device,
        bytes,
        D3D12_HEAP_TYPE_UPLOAD,
        D3D12_RESOURCE_STATE_GENERIC_READ,
    );
    let no_reads = D3D12_RANGE { Begin: 0, End: 0 };
    let mut ptr = std::ptr::null_mut();
    // SAFETY: the resource contains exactly words.len() dwords and no other code maps it.
    unsafe {
        resource
            .Map(0, Some(&no_reads), Some(&mut ptr))
            .expect("map upload");
        std::ptr::copy_nonoverlapping(words.as_ptr(), ptr.cast::<u32>(), words.len());
        resource.Unmap(0, None);
    }
    resource
}

fn dispatch(
    host: &Host,
    shader: &HostShader,
    uniform_slot: u32,
    groups: u32,
    words: usize,
) -> Vec<u32> {
    let (root, pipeline) = host
        .compute_pipeline(shader)
        .expect("create compute pipeline");
    let d = &host.device;
    let bytes = (words * size_of::<u32>()) as u64;
    let initial = upload(d, &vec![SENTINEL; words]);
    let mut uniform_words = [0u32; 64];
    uniform_words[0] = uniform_slot;
    let constants = upload(d, &uniform_words);
    let sources: Vec<_> = (0..HEAP_SLOTS)
        .map(|slot| {
            let words: Vec<_> = (0..WORDS).map(|word| data(slot, word)).collect();
            upload(d, &words)
        })
        .collect();
    let output = buffer(
        d,
        bytes,
        D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_COPY_DEST,
    );
    let readback = buffer(
        d,
        bytes,
        D3D12_HEAP_TYPE_READBACK,
        D3D12_RESOURCE_STATE_COPY_DEST,
    );
    // SAFETY: all buffers, binding objects, and heap descriptors outlive the fence.
    unsafe {
        let heap: ID3D12DescriptorHeap = d
            .CreateDescriptorHeap(&D3D12_DESCRIPTOR_HEAP_DESC {
                Type: D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV,
                NumDescriptors: HEAP_SLOTS as u32,
                Flags: D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE,
                NodeMask: 0,
            })
            .expect("create resource heap");
        let desc = D3D12_SHADER_RESOURCE_VIEW_DESC {
            Format: DXGI_FORMAT_R32_TYPELESS,
            ViewDimension: D3D12_SRV_DIMENSION_BUFFER,
            Shader4ComponentMapping: D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING,
            Anonymous: D3D12_SHADER_RESOURCE_VIEW_DESC_0 {
                Buffer: D3D12_BUFFER_SRV {
                    NumElements: WORDS as u32,
                    Flags: D3D12_BUFFER_SRV_FLAG_RAW,
                    ..Default::default()
                },
            },
        };
        let step =
            d.GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV) as usize;
        let first = heap.GetCPUDescriptorHandleForHeapStart();
        for (slot, source) in sources.iter().enumerate() {
            let handle = D3D12_CPU_DESCRIPTOR_HANDLE {
                ptr: first.ptr + slot * step,
            };
            d.CreateShaderResourceView(source, Some(&desc), handle);
        }
        let queue: ID3D12CommandQueue = d
            .CreateCommandQueue(&D3D12_COMMAND_QUEUE_DESC {
                Type: D3D12_COMMAND_LIST_TYPE_DIRECT,
                ..Default::default()
            })
            .expect("create direct queue");
        let alloc: ID3D12CommandAllocator = d
            .CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT)
            .expect("create allocator");
        let list: ID3D12GraphicsCommandList = d
            .CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, &alloc, None)
            .expect("create command list");
        list.CopyBufferRegion(&output, 0, &initial, 0, bytes);
        list.ResourceBarrier(&[transition(
            &output,
            D3D12_RESOURCE_STATE_COPY_DEST,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
        )]);
        list.SetDescriptorHeaps(&[Some(heap.clone())]);
        list.SetComputeRootSignature(&root);
        list.SetComputeRoot32BitConstant(0, 0, 0);
        list.SetComputeRootUnorderedAccessView(1, output.GetGPUVirtualAddress());
        list.SetComputeRootConstantBufferView(2, constants.GetGPUVirtualAddress());
        list.SetPipelineState(&pipeline);
        list.Dispatch(groups, 1, 1);
        list.ResourceBarrier(&[transition(
            &output,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
            D3D12_RESOURCE_STATE_COPY_SOURCE,
        )]);
        list.CopyBufferRegion(&readback, 0, &output, 0, bytes);
        list.Close().expect("close command list");
        queue.ExecuteCommandLists(&[Some(list.cast().expect("cast command list"))]);
        let fence: ID3D12Fence = d
            .CreateFence(0, D3D12_FENCE_FLAG_NONE)
            .expect("create fence");
        queue.Signal(&fence, 1).expect("signal fence");
        let start = std::time::Instant::now();
        while fence.GetCompletedValue() < 1 {
            d.GetDeviceRemovedReason().expect("live adapter");
            assert!(start.elapsed().as_secs() < 10, "dispatch did not complete");
            std::thread::yield_now();
        }
        let mut ptr = std::ptr::null_mut();
        let read = D3D12_RANGE {
            Begin: 0,
            End: bytes as usize,
        };
        readback
            .Map(0, Some(&read), Some(&mut ptr))
            .expect("map output");
        let output = std::slice::from_raw_parts(ptr.cast::<u32>(), words).to_vec();
        readback.Unmap(0, Some(&no_reads_range()));
        output
    }
}

fn no_reads_range() -> D3D12_RANGE {
    D3D12_RANGE { Begin: 0, End: 0 }
}

#[test]
#[ignore]
fn read_hoisted_heaps() {
    let path = std::env::var_os("HOIST_GPU_DXIL").expect("folder of validated DXIL");
    let path = std::path::PathBuf::from(path);
    let results = std::env::var_os("HOIST_GPU_RESULTS").expect("new output TSV");
    let vendor = std::env::var("HOIST_GPU_VENDOR").expect("expected adapter vendor in hex");
    let host = device(false).expect("hardware D3D12 device");
    let _guard = crate::emit::host::GPU_TEST_LOCK
        .lock()
        .unwrap_or_else(|e| e.into_inner());
    let mut waves = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
    let adapter = unsafe {
        let factory: IDXGIFactory4 =
            CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).expect("create DXGI factory");
        let adapter: IDXGIAdapter1 = factory
            .EnumAdapterByLuid(host.device.GetAdapterLuid())
            .expect("live ID3D12Device adapter");
        host.device
            .CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS1,
                (&raw mut waves).cast(),
                size_of_val(&waves) as u32,
            )
            .expect("query wave sizes");
        adapter.GetDesc1().expect("adapter descriptor")
    };
    assert_eq!(u32::from_str_radix(&vendor, 16).unwrap(), adapter.VendorId);
    assert_eq!(adapter.Flags & 2, 0);
    println!(
        "ADAPTER {:04x}:{:04x} flags={:#x} wave_min={} wave_max={}",
        adapter.VendorId,
        adapter.DeviceId,
        adapter.Flags,
        waves.WaveLaneCountMin,
        waves.WaveLaneCountMax
    );
    let mut out = BufWriter::new(fs::File::create_new(results).expect("open fresh results file"));
    writeln!(
        out,
        "case\twave\tmask\tuniform_slot\tword\texpected\tactual"
    )
    .unwrap();
    for wave in [32, 64] {
        if !(waves.WaveLaneCountMin..=waves.WaveLaneCountMax).contains(&wave) {
            continue;
        }
        for case in CASES {
            let groups = if case.starts_with("loop-") {
                GROUPS as u32
            } else {
                1
            };
            for mask in [127, 255] {
                let artifact = format!("{case}-w{wave}-opt{mask}.dxil");
                let shader = compute_shader(fs::read(path.join(&artifact)).expect(&artifact));
                for uniform_slot in 0..4 {
                    let want = expected(case, wave as usize, uniform_slot);
                    let got = dispatch(&host, &shader, uniform_slot as u32, groups, want.len());
                    for (word, (&a, &b)) in want.iter().zip(&got).enumerate() {
                        assert_eq!(a, b, "{artifact} slot {uniform_slot} word {word}");
                        writeln!(
                            out,
                            "{case}\t{wave}\t{mask}\t{uniform_slot}\t{word}\t{a:08x}\t{b:08x}"
                        )
                        .unwrap();
                    }
                }
                println!("PASS {artifact}, 4 CBV slots");
            }
        }
    }
    let mut region_differences = 0;
    if std::env::var_os("HOIST_GPU_REGION").is_some() {
        for mask in [127, 255] {
            let artifact = format!("region-opt{mask}.dxil");
            let shader = compute_shader(fs::read(path.join(&artifact)).expect(&artifact));
            let wave = 32;
            let uniform_slot = 2;
            let want = expected("region-uniform", wave, uniform_slot);
            let got = dispatch(&host, &shader, uniform_slot as u32, 1, want.len());
            let mut differences = 0;
            for (word, (&a, &b)) in want.iter().zip(&got).enumerate() {
                differences += usize::from(a != b);
                writeln!(
                    out,
                    "region-uniform\t{wave}\t{mask}\t{uniform_slot}\t{word}\t{a:08x}\t{b:08x}"
                )
                .unwrap();
            }
            println!("REGION {artifact}, {differences}/32 mismatches");
            region_differences += differences;
        }
    }
    out.flush().expect("write results");
    assert_eq!(
        region_differences, 0,
        "region-uniform resource-selection mismatch"
    );
}
