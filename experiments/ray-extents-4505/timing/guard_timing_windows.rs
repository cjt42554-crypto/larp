// SPDX-License-Identifier: GPL-3.0-or-later

use std::mem::{ManuallyDrop, size_of};
use std::path::Path;
use std::time::{Duration, Instant};

use windows::Win32::Graphics::Direct3D12::*;
use windows::Win32::Graphics::Dxgi::{
    CreateDXGIFactory2, DXGI_ADAPTER_FLAG_SOFTWARE, DXGI_CREATE_FACTORY_FLAGS, IDXGIAdapter1,
    IDXGIFactory4,
};
use windows::core::Interface;

use super::{
    Mode, RAYS, ROOT_WORDS, STRIDE, THREADS, filename, lower_delta, lower_sign, upper_delta,
    upper_sign, wrap_shader,
};
use crate::emit::{HostShader, host::Host};

const WARMUPS: u32 = 12;
const SAMPLES: u32 = 48;
const AB_ORDERS: &[&[usize]] = &[&[0, 1], &[1, 0]];
const ABC_ORDERS: &[&[usize]] = &[
    &[0, 1, 2],
    &[1, 2, 0],
    &[2, 0, 1],
    &[2, 1, 0],
    &[0, 2, 1],
    &[1, 0, 2],
];

struct Sample {
    order: &'static [usize],
    ticks: [u64; 3],
}

fn buffer(
    device: &ID3D12Device,
    bytes: u64,
    heap: D3D12_HEAP_TYPE,
    state: D3D12_RESOURCE_STATES,
) -> ID3D12Resource {
    let desc = D3D12_RESOURCE_DESC {
        Dimension: D3D12_RESOURCE_DIMENSION_BUFFER,
        Width: bytes,
        Height: 1,
        DepthOrArraySize: 1,
        MipLevels: 1,
        SampleDesc: windows::Win32::Graphics::Dxgi::Common::DXGI_SAMPLE_DESC {
            Count: 1,
            Quality: 0,
        },
        Layout: D3D12_TEXTURE_LAYOUT_ROW_MAJOR,
        Flags: if state == D3D12_RESOURCE_STATE_UNORDERED_ACCESS {
            D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS
        } else {
            D3D12_RESOURCE_FLAG_NONE
        },
        ..Default::default()
    };
    let properties = D3D12_HEAP_PROPERTIES {
        Type: heap,
        CreationNodeMask: 1,
        VisibleNodeMask: 1,
        ..Default::default()
    };
    let mut resource = None;
    // SAFETY: descriptors and the out slot remain live through the call.
    unsafe {
        device
            .CreateCommittedResource(
                &properties,
                D3D12_HEAP_FLAG_NONE,
                &desc,
                state,
                None,
                &mut resource,
            )
            .unwrap();
    }
    resource.unwrap()
}

fn transition(
    target: &ID3D12Resource,
    src: D3D12_RESOURCE_STATES,
    dst: D3D12_RESOURCE_STATES,
) -> D3D12_RESOURCE_BARRIER {
    D3D12_RESOURCE_BARRIER {
        Type: D3D12_RESOURCE_BARRIER_TYPE_TRANSITION,
        Flags: D3D12_RESOURCE_BARRIER_FLAG_NONE,
        Anonymous: D3D12_RESOURCE_BARRIER_0 {
            Transition: ManuallyDrop::new(D3D12_RESOURCE_TRANSITION_BARRIER {
                // SAFETY: this borrows a live COM pointer; the barrier never drops it.
                pResource: unsafe { std::mem::transmute_copy(target) },
                Subresource: D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,
                StateBefore: src,
                StateAfter: dst,
            }),
        },
    }
}

fn uav_barrier(target: &ID3D12Resource) -> D3D12_RESOURCE_BARRIER {
    D3D12_RESOURCE_BARRIER {
        Type: D3D12_RESOURCE_BARRIER_TYPE_UAV,
        Flags: D3D12_RESOURCE_BARRIER_FLAG_NONE,
        Anonymous: D3D12_RESOURCE_BARRIER_0 {
            UAV: ManuallyDrop::new(D3D12_RESOURCE_UAV_BARRIER {
                // SAFETY: this borrows a live COM pointer; the barrier never drops it.
                pResource: unsafe { std::mem::transmute_copy(target) },
            }),
        },
    }
}

fn read_buffer<T: Copy>(resource: &ID3D12Resource, elements: usize) -> Vec<T> {
    let range = D3D12_RANGE {
        Begin: 0,
        End: elements * size_of::<T>(),
    };
    let mut ptr = std::ptr::null_mut();
    // SAFETY: the completed resource holds the specified number of elements and maps aligned memory.
    unsafe {
        resource.Map(0, Some(&range), Some(&mut ptr)).unwrap();
        let words = std::slice::from_raw_parts(ptr.cast::<T>(), elements).to_vec();
        let no_write = D3D12_RANGE { Begin: 0, End: 0 };
        resource.Unmap(0, Some(&no_write));
        words
    }
}

fn expected(mode: Mode, lane: u32) -> [u32; 2] {
    let salt = lane.wrapping_mul(ROOT_WORDS[3]);
    let hi_salt = salt.wrapping_mul(3);
    let variation = ROOT_WORDS[2];
    let mut pair = [0u32; 2];
    for ray in 0..RAYS {
        let tmin = if mode.clamp_tmin() {
            ROOT_WORDS[0] ^ lower_sign(ray) ^ (salt.wrapping_add(lower_delta(ray)) & variation)
        } else {
            0
        };
        let tmax =
            ROOT_WORDS[1] ^ upper_sign(ray) ^ (hi_salt.wrapping_add(upper_delta(ray)) & variation);
        let clamped = f32::from_bits(tmin).max(0.0);
        pair[0] += u32::from(clamped <= f32::from_bits(tmax));
        pair[1] = pair[1].wrapping_add(clamped.to_bits());
    }
    pair
}

fn submit_and_wait(
    device: &ID3D12Device,
    queue: &ID3D12CommandQueue,
    list: &ID3D12GraphicsCommandList,
) {
    // SAFETY: the caller keeps the command list and all its resources live until the fence.
    unsafe {
        list.Close().unwrap();
        queue.ExecuteCommandLists(&[Some(list.cast().unwrap())]);
        let fence: ID3D12Fence = device.CreateFence(0, D3D12_FENCE_FLAG_NONE).unwrap();
        queue.Signal(&fence, 1).unwrap();
        let start = Instant::now();
        while fence.GetCompletedValue() < 1 {
            device.GetDeviceRemovedReason().expect("device removed");
            assert!(
                start.elapsed() < Duration::from_secs(30),
                "GPU wait exceeded 30 seconds"
            );
            std::thread::yield_now();
        }
    }
}

fn measure(
    host: &Host,
    shaders: &[HostShader],
    mode: Mode,
    groups: u32,
    first: usize,
) -> Vec<Sample> {
    let device = &host.device;
    let (root, base) = host.compute_pipeline(&shaders[0]).expect("baseline PSO");
    let mut pipelines = vec![base];
    for shader in &shaders[1..] {
        pipelines.push(
            host.compute_pipeline_with(&root, &shader.dxil)
                .expect("candidate PSO"),
        );
    }
    let orders = match shaders.len() {
        2 => AB_ORDERS,
        3 => ABC_ORDERS,
        _ => unreachable!("two or three variants"),
    };
    assert!(first < orders.len());
    let rounds = WARMUPS + SAMPLES;
    let stamps_per_round = shaders.len() * 2;
    let query_count = rounds * stamps_per_round as u32;
    let bytes = u64::from(groups * THREADS * STRIDE);
    // SAFETY: the command objects and buffers live through submit_and_wait; readback is after the fence.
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
        let mut queries: Option<ID3D12QueryHeap> = None;
        device
            .CreateQueryHeap(
                &D3D12_QUERY_HEAP_DESC {
                    Type: D3D12_QUERY_HEAP_TYPE_TIMESTAMP,
                    Count: query_count,
                    NodeMask: 0,
                },
                &mut queries,
            )
            .unwrap();
        let queries = queries.unwrap();
        let stamps = buffer(
            device,
            u64::from(query_count) * 8,
            D3D12_HEAP_TYPE_READBACK,
            D3D12_RESOURCE_STATE_COPY_DEST,
        );
        let target = buffer(
            device,
            bytes,
            D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
        );
        let control: Vec<_> = shaders
            .iter()
            .map(|_| {
                buffer(
                    device,
                    bytes,
                    D3D12_HEAP_TYPE_READBACK,
                    D3D12_RESOURCE_STATE_COPY_DEST,
                )
            })
            .collect();
        let barrier = uav_barrier(&target);
        let to_copy = transition(
            &target,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
            D3D12_RESOURCE_STATE_COPY_SOURCE,
        );
        let to_write = transition(
            &target,
            D3D12_RESOURCE_STATE_COPY_SOURCE,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
        );
        list.SetComputeRootSignature(&root);
        list.SetComputeRoot32BitConstants(
            0,
            ROOT_WORDS.len() as u32,
            ROOT_WORDS.as_ptr().cast(),
            0,
        );
        list.SetComputeRootUnorderedAccessView(1, target.GetGPUVirtualAddress());

        for i in 0..rounds as usize {
            let order = orders[(i + first) % orders.len()];
            for (slot, &variant) in order.iter().enumerate() {
                let stamp = (i * stamps_per_round + slot * 2) as u32;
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
            query_count,
            &stamps,
            0,
        );
        // The untimed checks share the output resource used by every timed pipeline.
        for (pipeline, scratch) in pipelines.iter().zip(&control) {
            list.SetPipelineState(pipeline);
            list.Dispatch(groups, 1, 1);
            list.ResourceBarrier(std::slice::from_ref(&to_copy));
            list.CopyBufferRegion(scratch, 0, &target, 0, bytes);
            list.ResourceBarrier(std::slice::from_ref(&to_write));
        }
        submit_and_wait(device, &queue, &list);
        let lanes = (groups * THREADS) as usize;
        let expected_output: Vec<_> = (0..lanes).map(|i| expected(mode, i as u32)).collect();
        for (variant, scratch) in control.iter().enumerate() {
            let readback = read_buffer::<[u32; 2]>(scratch, lanes);
            for (i, (actual, want)) in readback.iter().zip(&expected_output).enumerate() {
                assert_eq!(actual, want, "variant {variant}, lane {i}");
            }
        }
        println!(
            "CHECK {} lanes={lanes} variants={} exact",
            mode.label(),
            shaders.len()
        );
        println!(
            "FREQ timestamp_hz={}",
            queue.GetTimestampFrequency().unwrap()
        );
        let ticks = read_buffer::<u64>(&stamps, query_count as usize);
        ticks
            .chunks_exact(stamps_per_round)
            .enumerate()
            .skip(WARMUPS as usize)
            .map(|(i, round)| {
                let order = orders[(i + first) % orders.len()];
                let mut times = [0; 3];
                for (range, &variant) in round.chunks_exact(2).zip(order) {
                    assert!(range[1] > range[0], "expected positive GPU samples");
                    times[variant] = range[1] - range[0];
                }
                Sample {
                    order,
                    ticks: times,
                }
            })
            .collect()
    }
}

#[test]
#[ignore = "requires GE-Proton or Windows with a D3D12 SM 6.6 device"]
fn time_guard_pairs() {
    let out = std::env::var_os("RAY_GUARD_OUTPUT").expect("RAY_GUARD_OUTPUT");
    let out = Path::new(&out);
    std::fs::create_dir_all(out).unwrap();
    let base = std::env::var_os("RAY_GUARD_BASELINE").expect("RAY_GUARD_BASELINE");
    let cand = std::env::var_os("RAY_GUARD_CANDIDATE").expect("RAY_GUARD_CANDIDATE");
    let extra = std::env::var_os("RAY_GUARD_OPTIMIZED");
    let mut roots = vec![Path::new(&base), Path::new(&cand)];
    roots.extend(extra.as_deref().map(Path::new));
    let groups: u32 = std::env::var("RAY_GUARD_GROUPS")
        .map(|s| s.parse().unwrap())
        .unwrap_or(2048);
    let first: usize = std::env::var("RAY_GUARD_FIRST")
        .map(|s| s.parse().unwrap())
        .unwrap_or(0);
    let expected_vendor =
        u32::from_str_radix(&std::env::var("RAY_GUARD_VENDOR").unwrap(), 16).unwrap();
    assert!((1..=65535).contains(&groups));
    let host = Host::new().expect("normal hardware SM 6.6 host");
    let mut waves = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
    // SAFETY: standard DXGI and D3D12 identity/feature queries on a live host device.
    let adapter = unsafe {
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
    assert_eq!(adapter.VendorId, expected_vendor);
    assert_eq!(adapter.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
    println!(
        "DEVICE {:04x}:{:04x} wave_min={} wave_max={} groups={groups} threads={THREADS} rays={RAYS} first={first}",
        adapter.VendorId, adapter.DeviceId, waves.WaveLaneCountMin, waves.WaveLaneCountMax
    );
    for wave in [32, 64] {
        if wave < waves.WaveLaneCountMin || wave > waves.WaveLaneCountMax {
            println!("SKIP wave{wave} (outside D3D12 reported wave limits)");
            continue;
        }
        for mode in [Mode::ConstantZero, Mode::Dynamic] {
            let label = format!("wave{wave}-{}", mode.label());
            let shaders: Vec<_> = roots
                .iter()
                .map(|p| wrap_shader(std::fs::read(p.join(filename(mode, wave))).unwrap()))
                .collect();
            let results = measure(&host, &shaders, mode, groups, first);
            let mut tsv = String::from("round\torder\tbaseline_ticks\tcandidate_ticks");
            if extra.is_some() {
                tsv.push_str("\toptimized_ticks");
            }
            tsv.push('\n');
            for (i, sample) in results.into_iter().enumerate() {
                use std::fmt::Write;
                let order: String = sample.order.iter().map(|&v| ['A', 'B', 'C'][v]).collect();
                write!(tsv, "{i}\t{order}").unwrap();
                for ticks in &sample.ticks[..shaders.len()] {
                    write!(tsv, "\t{ticks}").unwrap();
                }
                tsv.push('\n');
            }
            std::fs::write(out.join(format!("{label}.tsv")), tsv).unwrap();
            println!("COMPLETE {label}");
        }
    }
}
