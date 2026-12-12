// SPDX-License-Identifier: GPL-3.0-or-later
//! Paired timings for split wave64 broadcasts with generated ALU and UAV inputs.

use super::*;
use std::fmt::Write as _;
use std::mem::ManuallyDrop;
use std::path::PathBuf;
use std::time::{Duration, Instant};

const THREADS: u32 = 128;
const INPUT_BYTES: u64 = 2048 * 128 * 4;
const WARMUP_PAIRS: usize = 8;
const SAMPLE_PAIRS: usize = 32;
const PROGRAMS: [&str; 6] = ["pure", "opaque", "memory", "mixed", "holes", "control"];
const DEPTHS: [u32; 4] = [1, 8, 32, 64];
const GROUPS: [u32; 2] = [512, 2048];

struct Adapter {
    vendor: u32,
    device: u32,
    wave: u32,
}

fn adapter() -> Adapter {
    match std::env::var("LANE_CARD").unwrap().as_str() {
        "radeon" => Adapter {
            vendor: 0x1002,
            device: 0x13c0,
            wave: 32,
        },
        "nvidia" => Adapter {
            vendor: 0x10de,
            device: 0x2d59,
            wave: 32,
        },
        gpu => panic!("unknown target GPU {gpu}"),
    }
}

fn env_path(name: &str) -> PathBuf {
    PathBuf::from(std::env::var_os(name).unwrap_or_else(|| panic!("missing {name}")))
}

fn shader(target: &Adapter, name: &str) -> HostShader {
    let _limit = VIEW_LIMIT_LOCK.read().unwrap_or_else(|e| e.into_inner());
    crate::emit::set_host_nvidia(target.vendor == 0x10de);
    crate::emit::set_host_amd(target.vendor == 0x1002);
    crate::emit::set_host_max_wave(target.wave);
    assert!(larp_core::wine::on_wine());
    let code = env_path("LANE_GUEST").join(format!("{name}.gcn"));
    let native = NativeProgram {
        stage: HwStage::Cs,
        wave64: true,
        vgprs: 32,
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
            rsrc2: 8 << 1 | 1 << 7,
            threads: [THREADS, 1, 1],
        }),
        code: std::fs::read(code).unwrap(),
    };
    let ir = ir::build(&native.code, native.wave64, native.vgprs).unwrap();
    let structured = structure::structure(&ir).unwrap();
    let bindings = resource::track(&ir, &native.layout, native.stage, Some(&structured)).unwrap();
    let io = io::raise(&ir, &native).unwrap();
    let container = crate::dxbc::Container {
        digest: [0; 16],
        version: (0, 0),
        size: 0,
        parts: Vec::new(),
        raw: &[],
    };
    let shader = crate::emit::emit(&container, &native, &ir, &structured, &io, &bindings).unwrap();
    assert!(shader.samplers.is_empty() && shader.static_samplers.is_empty());
    shader
}

#[test]
#[ignore = "emits the generated split wave64 programs"]
fn emit_chains() {
    let dir = env_path("LANE_OUTPUT");
    let target = adapter();
    for kind in PROGRAMS {
        for depth in DEPTHS {
            let name = format!("{kind}-{depth}");
            let mut program = shader(&target, &name);
            std::fs::write(
                dir.join(format!("{name}.dxil")),
                std::mem::take(&mut program.dxil),
            )
            .unwrap();
            std::fs::write(
                dir.join(format!("{name}.bindings")),
                format!("{program:#?}\n"),
            )
            .unwrap();
        }
    }
}

fn verify_adapter(host: &Host, target: &Adapter) {
    // SAFETY: Query the adapter LUID and options of this live device.
    unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
        let adapter: IDXGIAdapter1 = factory
            .EnumAdapterByLuid(host.device.GetAdapterLuid())
            .unwrap();
        let desc = adapter.GetDesc1().unwrap();
        assert_eq!(
            (desc.VendorId, desc.DeviceId),
            (target.vendor, target.device)
        );
        assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
        let mut options = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
        host.device
            .CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS1,
                (&raw mut options).cast(),
                size_of_val(&options) as u32,
            )
            .unwrap();
        assert!(options.WaveLaneCountMin <= target.wave && target.wave <= options.WaveLaneCountMax);
        println!(
            "adapter={:04x}:{:04x} flags={:#x} requested_wave={} available_waves={}..={}",
            target.vendor,
            target.device,
            desc.Flags,
            target.wave,
            options.WaveLaneCountMin,
            options.WaveLaneCountMax
        );
    }
}

fn read_buffer<T: Copy>(resource: &ID3D12Resource, count: usize) -> Vec<T> {
    let range = D3D12_RANGE {
        Begin: 0,
        End: count * size_of::<T>(),
    };
    let mut ptr = std::ptr::null_mut();
    // SAFETY: The fence has completed and the readback buffer has room for these values.
    unsafe {
        resource.Map(0, Some(&range), Some(&mut ptr)).unwrap();
        let out = std::slice::from_raw_parts(ptr.cast::<T>(), count).to_vec();
        resource.Unmap(0, Some(&D3D12_RANGE { Begin: 0, End: 0 }));
        out
    }
}

fn verify_words(words: &[u32], expected: &[u32], variant: usize) -> u64 {
    let mut hash = 0xcbf29ce484222325u64;
    assert_eq!(expected.len(), THREADS as usize);
    for (lane, &v) in words.iter().enumerate() {
        let want = expected[lane % expected.len()];
        assert_eq!(
            v, want,
            "program {variant}, output {lane}: {v:#010x}, expected {want:#010x}"
        );
        hash = (hash ^ u64::from(v)).wrapping_mul(0x100000001b3);
    }
    hash
}

struct Workload<'a> {
    name: &'a str,
    roots: &'a [u32],
    index: usize,
    expected: &'a [u32],
    groups: u32,
}

fn replay(
    host: &Host,
    programs: &[HostShader; 2],
    work: Workload<'_>,
    first: Option<usize>,
    rows: &mut String,
) {
    let Workload {
        name,
        roots,
        index,
        expected,
        groups,
    } = work;
    let device = &host.device;
    let [(root, main), (_, other)] = programs
        .each_ref()
        .map(|s| host.compute_pipeline(s).unwrap());
    let pipelines = [main, other];
    let program = &programs[0];
    let lanes = groups * THREADS;
    let words = lanes;
    let bytes = u64::from(words) * 4;
    // SAFETY: All graphics objects remain live until completion and ranges fit their buffers.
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
        assert!(bytes <= INPUT_BYTES);
        let output = buffer(
            device,
            INPUT_BYTES + bytes,
            D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_COPY_DEST,
        );
        let sentinel = buffer(
            device,
            bytes,
            D3D12_HEAP_TYPE_UPLOAD,
            D3D12_RESOURCE_STATE_GENERIC_READ,
        );
        let mut p = std::ptr::null_mut();
        sentinel.Map(0, None, Some(&mut p)).unwrap();
        std::ptr::write_bytes(p.cast::<u8>(), 0xa5, bytes as usize);
        sentinel.Unmap(0, None);
        // The upper window is immutable throughout this trial. Every group receives
        // the same nonconstant inputs, at addresses disjoint from every output.
        let inputs = buffer(
            device,
            bytes,
            D3D12_HEAP_TYPE_UPLOAD,
            D3D12_RESOURCE_STATE_GENERIC_READ,
        );
        inputs.Map(0, None, Some(&mut p)).unwrap();
        for i in 0..words {
            let word = (i % THREADS).wrapping_mul(0x9e37_79b1).wrapping_add(0x37a5_11cd);
            p.cast::<u32>().add(i as usize).write(word);
        }
        inputs.Unmap(0, None);
        list.CopyBufferRegion(&output, INPUT_BYTES, &inputs, 0, bytes);
        list.CopyBufferRegion(&output, 0, &sentinel, 0, bytes);
        list.ResourceBarrier(&[transition(
            &output,
            D3D12_RESOURCE_STATE_COPY_DEST,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
        )]);
        let readback: [ID3D12Resource; 2] = std::array::from_fn(|_| {
            buffer(
                device,
                bytes,
                D3D12_HEAP_TYPE_READBACK,
                D3D12_RESOURCE_STATE_COPY_DEST,
            )
        });
        let heap: ID3D12DescriptorHeap = device
            .CreateDescriptorHeap(&D3D12_DESCRIPTOR_HEAP_DESC {
                Type: D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV,
                NumDescriptors: 1,
                Flags: D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE,
                NodeMask: 0,
            })
            .unwrap();
        let cpu = heap.GetCPUDescriptorHandleForHeapStart();
        let raw = D3D12_UNORDERED_ACCESS_VIEW_DESC {
            Format: DXGI_FORMAT_R32_TYPELESS,
            ViewDimension: D3D12_UAV_DIMENSION_BUFFER,
            Anonymous: D3D12_UNORDERED_ACCESS_VIEW_DESC_0 {
                Buffer: D3D12_BUFFER_UAV {
                    FirstElement: 0,
                    NumElements: (INPUT_BYTES / 4) as u32 + words,
                    Flags: D3D12_BUFFER_UAV_FLAG_RAW,
                    ..Default::default()
                },
            },
        };
        device.CreateUnorderedAccessView(&output, None, Some(&raw), cpu);
        list.SetDescriptorHeaps(&[Some(heap.clone())]);
        list.SetComputeRootSignature(&root);

        assert!(program.root_uavs.is_empty());
        let mut views: Vec<_> = program
            .root_cbvs
            .iter()
            .map(|&s| (s, 0))
            .chain(program.root_srvs.iter().map(|&s| (s, 1)))
            .collect();
        views.sort_unstable();
        views.dedup();
        let zeros = buffer(
            device,
            1 << 16,
            D3D12_HEAP_TYPE_UPLOAD,
            D3D12_RESOURCE_STATE_GENERIC_READ,
        );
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
        let mut data = vec![0; program.user_data_dwords() as usize];
        for u in &program.user_data {
            data[u.index as usize] = match (u.root, u.slot) {
                (RootType::Constants, 0) => roots[u.dword as usize],
                (RootType::Table, 1)
                | (RootType::Other(crate::emit::USER_ZERO | crate::emit::USER_GROUP_BASE), 0) => 0,
                key => panic!("unexpected binding {key:?}"),
            };
        }
        list.SetComputeRoot32BitConstants(0, data.len() as u32, data.as_ptr().cast(), 0);

        let samples = first.map(|first| {
            let count = ((WARMUP_PAIRS + SAMPLE_PAIRS) * 4) as u32;
            let mut queries = None::<ID3D12QueryHeap>;
            device
                .CreateQueryHeap(
                    &D3D12_QUERY_HEAP_DESC {
                        Type: D3D12_QUERY_HEAP_TYPE_TIMESTAMP,
                        Count: count,
                        NodeMask: 0,
                    },
                    &mut queries,
                )
                .unwrap();
            let queries = queries.unwrap();
            let stamps = buffer(
                device,
                u64::from(count) * 8,
                D3D12_HEAP_TYPE_READBACK,
                D3D12_RESOURCE_STATE_COPY_DEST,
            );
            let barrier = D3D12_RESOURCE_BARRIER {
                Type: D3D12_RESOURCE_BARRIER_TYPE_UAV,
                Flags: D3D12_RESOURCE_BARRIER_FLAG_NONE,
                Anonymous: D3D12_RESOURCE_BARRIER_0 {
                    UAV: ManuallyDrop::new(D3D12_RESOURCE_UAV_BARRIER {
                        pResource: std::mem::transmute_copy(&output),
                    }),
                },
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
            list.ResourceBarrier(&[transition(
                &output,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                D3D12_RESOURCE_STATE_COPY_DEST,
            )]);
            list.CopyBufferRegion(&output, 0, &sentinel, 0, bytes);
            list.ResourceBarrier(&[transition(
                &output,
                D3D12_RESOURCE_STATE_COPY_DEST,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
            )]);
            list.SetPipelineState(pipeline);
            list.Dispatch(groups, 1, 1);
            list.ResourceBarrier(&[transition(
                &output,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                D3D12_RESOURCE_STATE_COPY_SOURCE,
            )]);
            list.CopyBufferRegion(back, 0, &output, 0, bytes);
            list.ResourceBarrier(&[transition(
                &output,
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
                start.elapsed() < Duration::from_secs(60),
                "dispatch stalled"
            );
            std::thread::sleep(Duration::from_millis(1));
        }
        device
            .GetDeviceRemovedReason()
            .expect("device removed during readback");
        let digests: [u64; 2] = std::array::from_fn(|variant| {
            let result = read_buffer::<u32>(&readback[variant], words as usize);
            verify_words(&result, expected, variant)
        });
        assert_eq!(digests[0], digests[1]);
        println!(
            "readback program={name} root_set={index} groups={groups} words_per_variant={words} hash={:016x}",
            digests[0]
        );
        if let Some((_queries, stamps, count, first)) = samples {
            let frequency = queue.GetTimestampFrequency().unwrap();
            assert!(frequency > 0);
            let ticks = read_buffer::<u64>(&stamps, count as usize);
            for (pair, q) in ticks.chunks_exact(4).enumerate().skip(WARMUP_PAIRS) {
                assert!(
                    q[0] <= q[1] && q[1] <= q[2] && q[2] <= q[3],
                    "unordered timestamps {q:?}"
                );
                let (head, tail) = (q[1] - q[0], q[3] - q[2]);
                let (order, a, b) = if (pair + first) % 2 == 0 {
                    ("AB", head, tail)
                } else {
                    ("BA", tail, head)
                };
                writeln!(
                    rows,
                    "{name}\t{index}\t{groups}\t{first}\t{}\t{order}\t{frequency}\t{a}\t{b}",
                    pair - WARMUP_PAIRS
                )
                .unwrap();
            }
        }
    }
}

#[test]
#[ignore = "plays both candidates on the specified physical D3D12 adapter"]
fn compare_chains() {
    let target = adapter();
    let Ok(host) = device(false) else {
        eprintln!("no compatible physical adapter, skipping the timing test");
        return;
    };
    verify_adapter(&host, &target);
    let dir = env_path("LANE_OUTPUT");
    let mut rows = String::from("program\troot\tgroups\tpass\tpair\torder\thz\ta_ticks\tb_ticks\n");
    let time = std::env::var_os("LANE_TIMING").is_some();
    let filter = std::env::var("LANE_KIND").unwrap_or_else(|_| PROGRAMS.join(","));
    let reverse = std::env::var_os("LANE_REVERSE").is_some();
    let mut checked = 0;
    let mut kinds = PROGRAMS;
    let mut depths = DEPTHS;
    if reverse { kinds.reverse(); depths.reverse(); }
    for kind in kinds {
        if !filter.split(',').any(|s| s == kind) {
            continue;
        }
        for depth in depths {
            let name = format!("{kind}-{depth}");
            let mut template = shader(&target, &name);
            template.dxil.clear();
            let programs = ["LANE_A", "LANE_B"].map(|arm| {
                let mut program = template.clone();
                let stem = env_path(arm).join(&name);
                assert_eq!(
                    format!("{program:#?}\n"),
                    std::fs::read_to_string(stem.with_extension("bindings")).unwrap()
                );
                program.dxil = std::fs::read(stem.with_extension("dxil")).unwrap();
                program
            });
            let oracle =
                std::fs::read(env_path("LANE_GUEST").join(format!("{name}.oracle"))).unwrap();
            let cases: Vec<u32> = oracle
                .chunks_exact(4)
                .map(|x| u32::from_le_bytes(x.try_into().unwrap()))
                .collect();
            assert_eq!(cases.len(), 2 * 132);
            for (index, case) in cases.chunks_exact(132).enumerate() {
                let (roots, expected) = case.split_at(4);
                if time {
                    for groups in GROUPS {
                        let work = Workload {
                            name: &name,
                            index,
                            roots,
                            expected,
                            groups,
                        };
                        replay(&host, &programs, work, Some(index ^ usize::from(reverse)), &mut rows);
                    }
                } else {
                    let work = Workload {
                        name: &name,
                        index,
                        roots,
                        expected,
                        groups: 8,
                    };
                    replay(&host, &programs, work, None, &mut rows);
                }
                checked += 1;
            }
        }
    }
    assert!(checked > 0);
    if time {
        std::fs::write(dir.join("pairs.tsv"), rows).unwrap();
    }
}
