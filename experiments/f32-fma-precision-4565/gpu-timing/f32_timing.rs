// SPDX-License-Identifier: GPL-3.0-or-later
//! Paired timing for ordinary finite f32 FMA and FMAC through the Larp emitter.

use std::fmt::Write;
use std::mem::ManuallyDrop;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use super::*;

const STRIDE: u32 = 16;
const STEPS: u32 = 32;
const WARMUPS: usize = 12;
const SAMPLES: usize = 48;
const INPUT: [u32; 4] = [0x3d00_0000, 0x3fa0_0000, 0x3f40_0000, 0];

struct TestDevice {
    wave: u32,
    identity: (u32, u32),
}

impl TestDevice {
    fn from_environment() -> Self {
        let wave = std::env::var("F32_TIMING_WAVE").map_or(64, |x| x.parse().unwrap());
        let identity = match wave {
            64 => (0x1002, 0x13c0),
            32 => (0x10de, 0x2d59),
            _ => panic!("expected wave32 or wave64"),
        };
        Self { wave, identity }
    }

    fn configure_emitter(&self) {
        super::super::super::set_host_nvidia(self.identity.0 == 0x10de);
        super::super::super::set_host_max_wave(self.wave);
    }
}

#[derive(Clone, Copy)]
enum Shape {
    FmaDependent,
    FmaIndependent,
    FmacDependent,
    FmacIndependent,
}

const SHAPES: [Shape; 4] = [
    Shape::FmaDependent,
    Shape::FmaIndependent,
    Shape::FmacDependent,
    Shape::FmacIndependent,
];

impl Shape {
    fn label(self) -> &'static str {
        match self {
            Self::FmaDependent => "fma-dependent",
            Self::FmaIndependent => "fma-independent",
            Self::FmacDependent => "fmac-dependent",
            Self::FmacIndependent => "fmac-independent",
        }
    }

    fn independent(self) -> bool {
        matches!(self, Self::FmaIndependent | Self::FmacIndependent)
    }

    fn append(self, code: &mut Vec<u32>, acc: u8) {
        match self {
            Self::FmaDependent | Self::FmaIndependent => {
                let sources =
                    u32::from(vgpr(9)) | u32::from(vgpr(10)) << 9 | u32::from(vgpr(acc)) << 18;
                code.extend([0x35 << 26 | 0x14b << 16 | u32::from(acc), sources]);
            }
            Self::FmacDependent | Self::FmacIndependent => {
                code.push(vop2(0x2b, acc, vgpr(9), 10));
            }
        }
    }
}

fn vop2(op: u8, dst: u8, a: u16, b: u8) -> u32 {
    u32::from(op) << 25 | u32::from(dst) << 17 | u32::from(b) << 9 | u32::from(a)
}

fn guest_code(shape: Shape, wave: u32) -> Vec<u8> {
    let mut code = vec![vop1(1, 7, sgpr(5)), s_mov_b32(5, 128)];
    code.extend(s_load_dwordx4(12, 4));
    // LLVM gfx1036 encodings of v_mbcnt_lo_u32_b32 v0, -1, 0
    // and v_mbcnt_hi_u32_b32 v0, -1, v0. v0 is a physical wave lane.
    code.extend([0xd765_0000, 0x0001_00c1]);
    if wave == 64 {
        code.extend([0xd766_0000, 0x0002_00c1]);
    }
    code.push(vop2(0x1a, 7, 128 + wave.trailing_zeros() as u16, 7)); // Group * wave size.
    code.push(vop2(0x1c, 7, vgpr(0), 7));
    code.push(vop2(0x1a, 8, 132, 7)); // Output byte offset.

    code.push(vop2(0x1b, 7, 135, 7)); // Eight dyadic input variations.
    code.push(vop2(0x1a, 7, 143, 7));
    code.push(vop2(0x1c, 1, sgpr(0), 7));
    code.push(vop1(1, 2, sgpr(1)));
    code.push(vop2(0x1c, 3, sgpr(2), 7));
    for j in 1..=3 {
        code.extend([vop2(0x1d, 3 + j, 255, 3), u32::from(j) * 0x0001_0000]);
    }
    for i in 0..STEPS as u8 {
        // Distinct dyadic factors for each update prevent the compiler factoring
        // one repeated product out of the entire accumulation.
        code.extend([vop2(0x1d, 9, 255, 1), u32::from(i) << 18]);
        code.extend([vop2(0x1d, 10, 255, 2), u32::from(i.reverse_bits()) << 13]);
        let acc = 3 + if shape.independent() { i % 4 } else { 0 };
        shape.append(&mut code, acc);
    }
    // Retain all four values with one 16-byte store in each workload.
    let mut store = mubuf(0x1e, 3, 8, 12, false, 0);
    store[0] |= 1 << 12; // OFFEN
    code.extend(store);
    code.push(S_ENDPGM);
    code.into_iter().flat_map(u32::to_le_bytes).collect()
}

fn kernel(shape: Shape, wave: u32) -> HostShader {
    let native = NativeProgram {
        stage: HwStage::Cs,
        wave64: wave == 64,
        vgprs: 12,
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
            rsrc2: 5 << 1 | 1 << 7,
            threads: [wave, 1, 1],
        }),
        code: guest_code(shape, wave),
    };
    let p = ir::build(&native.code, native.wave64, native.vgprs).unwrap();
    let st = structure::structure(&p).unwrap();
    let resources = resource::track(&p, &native.layout, native.stage, Some(&st)).unwrap();
    let io = io::raise(&p, &native).unwrap();
    let container = crate::dxbc::Container {
        digest: [0; 16],
        version: (0, 0),
        size: 0,
        parts: Vec::new(),
        raw: &[],
    };
    super::super::super::emit(&container, &native, &p, &st, &io, &resources).unwrap()
}

fn binding_metadata(mut program: HostShader) -> String {
    program.dxil.clear();
    format!("{program:#?}\n")
}

fn env_path(name: &str) -> PathBuf {
    PathBuf::from(std::env::var_os(name).unwrap_or_else(|| panic!("set {name}")))
}

#[test]
#[ignore = "emits local synthetic timing shaders"]
fn emit_f32_timing() {
    let dir = env_path("F32_TIMING_OUTPUT");
    std::fs::create_dir_all(&dir).unwrap();
    let target = TestDevice::from_environment();
    target.configure_emitter();
    for shape in SHAPES {
        let label = shape.label();
        let shader = kernel(shape, target.wave);
        std::fs::write(
            dir.join(format!("{label}.gcn")),
            guest_code(shape, target.wave),
        )
        .unwrap();
        std::fs::write(dir.join(format!("{label}.dxil")), &shader.dxil).unwrap();
        std::fs::write(
            dir.join(format!("{label}.bindings")),
            binding_metadata(shader),
        )
        .unwrap();
    }
}

fn device_identity(host: &Host, target: &TestDevice) {
    let mut waves = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
    // SAFETY: The feature query uses a sized buffer and this live D3D12 device.
    let desc = unsafe {
        host.device
            .CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS1,
                (&raw mut waves).cast(),
                size_of::<D3D12_FEATURE_DATA_D3D12_OPTIONS1>() as u32,
            )
            .unwrap();
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory
            .EnumAdapterByLuid(host.device.GetAdapterLuid())
            .unwrap();
        adapter.GetDesc1().unwrap()
    };
    assert_eq!(
        (desc.VendorId, desc.DeviceId),
        target.identity,
        "unexpected physical D3D12 device"
    );
    assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    assert!(
        waves.WaveOps.as_bool()
            && waves.WaveLaneCountMin <= target.wave
            && waves.WaveLaneCountMax == target.wave
    );
    println!(
        "DEVICE {:04x}:{:04x} flags={:#x} wave_min={} wave_max={}",
        desc.VendorId, desc.DeviceId, desc.Flags, waves.WaveLaneCountMin, waves.WaveLaneCountMax
    );
}

fn read_buffer<T: Copy>(resource: &ID3D12Resource, count: usize) -> Vec<T> {
    let range = D3D12_RANGE {
        Begin: 0,
        End: count * size_of::<T>(),
    };
    let mut ptr = std::ptr::null_mut();
    // SAFETY: The fence has completed and the readback buffer has room for count aligned values.
    unsafe {
        resource.Map(0, Some(&range), Some(&mut ptr)).unwrap();
        let out = std::slice::from_raw_parts(ptr.cast::<T>(), count).to_vec();
        resource.Unmap(0, Some(&D3D12_RANGE { Begin: 0, End: 0 }));
        out
    }
}

fn filled_upload(device: &ID3D12Device, bytes: u64, fill: u8) -> ID3D12Resource {
    let upload = buffer(
        device,
        bytes,
        D3D12_HEAP_TYPE_UPLOAD,
        D3D12_RESOURCE_STATE_GENERIC_READ,
    );
    let mut ptr = std::ptr::null_mut();
    // SAFETY: bytes is the allocated size, and this upload is writable before GPU submission.
    unsafe {
        upload.Map(0, None, Some(&mut ptr)).unwrap();
        std::ptr::write_bytes(ptr.cast::<u8>(), fill, bytes as usize);
        upload.Unmap(0, None);
    }
    upload
}

fn measure(
    host: &Host,
    shaders: [HostShader; 2],
    groups: u32,
    threads: u32,
    first: usize,
    expected: &[[u32; 4]; 8],
) -> (String, u64, [Vec<[u32; 4]>; 2]) {
    let device = &host.device;
    let [(root, a), (_, b)] = shaders
        .each_ref()
        .map(|s| host.compute_pipeline(s).unwrap());
    let pipelines = [a, b];
    let shader = &shaders[0];
    let lanes = groups * threads;
    let bytes = u64::from(lanes) * u64::from(STRIDE);
    let rounds = WARMUPS + SAMPLES;
    let queries_count = (rounds * 4) as u32;
    // SAFETY: All graphics objects remain live until the fence and readback ranges are bounded.
    unsafe {
        let queue: ID3D12CommandQueue = device
            .CreateCommandQueue(&D3D12_COMMAND_QUEUE_DESC {
                Type: D3D12_COMMAND_LIST_TYPE_DIRECT,
                ..Default::default()
            })
            .unwrap();
        let allocator: ID3D12CommandAllocator = device
            .CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT)
            .unwrap();
        let list: ID3D12GraphicsCommandList = device
            .CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, &allocator, None)
            .unwrap();
        let mut queries = None::<ID3D12QueryHeap>;
        device
            .CreateQueryHeap(
                &D3D12_QUERY_HEAP_DESC {
                    Type: D3D12_QUERY_HEAP_TYPE_TIMESTAMP,
                    Count: queries_count,
                    NodeMask: 0,
                },
                &mut queries,
            )
            .unwrap();
        let queries = queries.unwrap();
        let target = buffer(
            device,
            bytes,
            D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
        );
        let stamps = buffer(
            device,
            u64::from(queries_count) * 8,
            D3D12_HEAP_TYPE_READBACK,
            D3D12_RESOURCE_STATE_COPY_DEST,
        );
        let readbacks: [ID3D12Resource; 2] = std::array::from_fn(|_| {
            buffer(
                device,
                bytes,
                D3D12_HEAP_TYPE_READBACK,
                D3D12_RESOURCE_STATE_COPY_DEST,
            )
        });
        let zeros = filled_upload(device, 1 << 16, 0);
        let sentinel = filled_upload(device, bytes, 0xa5);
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
                    NumElements: (bytes / 4) as u32,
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

        let mut views: Vec<_> = shader
            .root_cbvs
            .iter()
            .map(|&slot| (slot, 0))
            .chain(shader.root_srvs.iter().map(|&slot| (slot, 1)))
            .collect();
        views.sort_unstable();
        views.dedup();
        assert!(shader.root_uavs.is_empty());
        for (i, &(_, kind)) in views.iter().enumerate() {
            let param = 1 + i as u32;
            let addr = zeros.GetGPUVirtualAddress();
            if kind == 0 {
                list.SetComputeRootConstantBufferView(param, addr);
            } else {
                list.SetComputeRootShaderResourceView(param, addr);
            }
        }
        let mut data = vec![0; shader.user_data_dwords() as usize];
        for u in &shader.user_data {
            data[u.index as usize] = match (u.root, u.slot) {
                (RootType::Constants, 0) => INPUT[u.dword as usize],
                (RootType::Table, 1)
                | (RootType::Other(crate::emit::USER_ZERO | crate::emit::USER_GROUP_BASE), 0) => 0,
                key => panic!("unexpected binding {key:?}"),
            };
        }
        list.SetComputeRoot32BitConstants(0, data.len() as u32, data.as_ptr().cast(), 0);

        let barrier = D3D12_RESOURCE_BARRIER {
            Type: D3D12_RESOURCE_BARRIER_TYPE_UAV,
            Flags: D3D12_RESOURCE_BARRIER_FLAG_NONE,
            Anonymous: D3D12_RESOURCE_BARRIER_0 {
                UAV: ManuallyDrop::new(D3D12_RESOURCE_UAV_BARRIER {
                    pResource: std::mem::transmute_copy(&target),
                }),
            },
        };
        for i in 0..rounds {
            let head = (i + first) % 2;
            for (slot, variant) in [head, 1 - head].into_iter().enumerate() {
                let stamp = (4 * i + 2 * slot) as u32;
                list.SetPipelineState(&pipelines[variant]);
                list.EndQuery(&queries, D3D12_QUERY_TYPE_TIMESTAMP, stamp);
                list.Dispatch(groups, 1, 1);
                list.EndQuery(&queries, D3D12_QUERY_TYPE_TIMESTAMP, stamp + 1);
                list.ResourceBarrier(std::slice::from_ref(&barrier));
            }
        }
        list.ResolveQueryData(
            &queries,
            D3D12_QUERY_TYPE_TIMESTAMP,
            0,
            queries_count,
            &stamps,
            0,
        );

        for (pipeline, back) in pipelines.iter().zip(&readbacks) {
            list.ResourceBarrier(&[transition(
                &target,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                D3D12_RESOURCE_STATE_COPY_DEST,
            )]);
            list.CopyBufferRegion(&target, 0, &sentinel, 0, bytes);
            list.ResourceBarrier(&[transition(
                &target,
                D3D12_RESOURCE_STATE_COPY_DEST,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
            )]);
            list.SetPipelineState(pipeline);
            list.Dispatch(groups, 1, 1);
            list.ResourceBarrier(&[transition(
                &target,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                D3D12_RESOURCE_STATE_COPY_SOURCE,
            )]);
            list.CopyBufferRegion(back, 0, &target, 0, bytes);
            list.ResourceBarrier(&[transition(
                &target,
                D3D12_RESOURCE_STATE_COPY_SOURCE,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
            )]);
        }
        list.Close().unwrap();
        queue.ExecuteCommandLists(&[Some(list.cast().unwrap())]);
        let fence: ID3D12Fence = device.CreateFence(0, D3D12_FENCE_FLAG_NONE).unwrap();
        queue.Signal(&fence, 1).unwrap();
        let start = Instant::now();
        while fence.GetCompletedValue() < 1 {
            device.GetDeviceRemovedReason().expect("device removed");
            assert!(
                start.elapsed() < Duration::from_secs(15),
                "timing dispatch stalled"
            );
            std::thread::yield_now();
        }
        device
            .GetDeviceRemovedReason()
            .expect("device removed during readback");

        let actual = readbacks
            .each_ref()
            .map(|back| read_buffer::<[u32; 4]>(back, lanes as usize));
        for (variant, words) in actual.iter().enumerate() {
            for (index, &output) in words.iter().enumerate() {
                assert_eq!(
                    output,
                    expected[index % 8],
                    "variant {variant} lane address {index}"
                );
            }
        }
        let ticks = read_buffer::<u64>(&stamps, queries_count as usize);
        let mut rows = String::from("round\torder\tbase_ticks\tpatch_ticks\n");
        for (i, pair) in ticks.chunks_exact(4).enumerate().skip(WARMUPS) {
            assert!(pair[1] > pair[0] && pair[3] > pair[2]);
            let (head, tail) = (pair[1] - pair[0], pair[3] - pair[2]);
            let (order, a, b) = if (i + first) % 2 == 0 {
                ("AB", head, tail)
            } else {
                ("BA", tail, head)
            };
            writeln!(rows, "{}\t{order}\t{a}\t{b}", i - WARMUPS).unwrap();
        }
        (rows, queue.GetTimestampFrequency().unwrap(), actual)
    }
}

fn expected(dir: &Path, label: &str) -> [[u32; 4]; 8] {
    let text = std::fs::read_to_string(dir.join(format!("{label}.expected"))).unwrap();
    let words: Vec<_> = text
        .split_whitespace()
        .map(|s| u32::from_str_radix(s, 16).unwrap())
        .collect();
    assert_eq!(words.len(), 32);
    std::array::from_fn(|i| words[i * 4..i * 4 + 4].try_into().unwrap())
}

#[test]
#[ignore = "needs the selected physical GPU"]
fn time_f32_pairs() {
    let [baseline, patch, oracle, out] = [
        "F32_TIMING_BASE",
        "F32_TIMING_PATCH",
        "F32_TIMING_EXPECTED",
        "F32_TIMING_OUTPUT",
    ]
    .map(env_path);
    let target = TestDevice::from_environment();
    let threads = target.wave;
    let groups =
        std::env::var("F32_TIMING_GROUPS").map_or(131_072 / threads, |x| x.parse().unwrap());
    let first: usize = std::env::var("F32_TIMING_FIRST").map_or(0, |x| x.parse().unwrap());
    assert!((1..=4096).contains(&groups) && first <= 1);
    std::fs::create_dir_all(&out).unwrap();

    let host = device(false).expect("hardware D3D12 device");
    device_identity(&host, &target);
    target.configure_emitter();
    let mut shapes = SHAPES;
    if first == 1 {
        shapes.reverse();
    }
    for shape in shapes {
        let label = shape.label();
        let a = kernel(shape, threads);
        let bindings = format!("{label}.bindings");
        for dir in [&baseline, &patch] {
            assert_eq!(
                std::fs::read_to_string(dir.join(&bindings)).unwrap(),
                binding_metadata(a.clone())
            );
            assert_eq!(
                std::fs::read(dir.join(format!("{label}.gcn"))).unwrap(),
                guest_code(shape, threads)
            );
        }
        let name = format!("{label}.dxil");
        assert_eq!(a.dxil, std::fs::read(baseline.join(&name)).unwrap());
        let mut b = a.clone();
        b.dxil = std::fs::read(patch.join(&name)).unwrap();
        assert_ne!(a.dxil, b.dxil);
        let sizes = (a.dxil.len(), b.dxil.len());
        let oracle_shape = if shape.independent() {
            "independent"
        } else {
            "dependent"
        };
        let (samples, hz, values) = measure(
            &host,
            [a, b],
            groups,
            threads,
            first,
            &expected(&oracle, oracle_shape),
        );
        std::fs::write(out.join(format!("{label}.tsv")), samples).unwrap();
        for (version, result) in ["base", "patch"].into_iter().zip(values) {
            let bytes: Vec<_> = result
                .into_iter()
                .flatten()
                .flat_map(u32::to_le_bytes)
                .collect();
            std::fs::write(out.join(format!("{label}.{version}.bin")), bytes).unwrap();
        }
        println!(
            "RESULT {label} hz={hz} groups={groups} threads={threads} f32_ops_per_thread={STEPS} \
                 warmups={WARMUPS} pairs={SAMPLES} readback_checked_per_variant={} dxil_bytes={}/{}",
            groups * threads,
            sizes.0,
            sizes.1
        );
    }
}
