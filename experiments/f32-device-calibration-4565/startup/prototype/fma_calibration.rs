//! One-shot comparison of ordinary and precise FMad on the host device.

use std::time::{Duration, Instant};

use windows::Win32::Foundation::HANDLE;
use windows::Win32::Graphics::Direct3D12::*;
use windows::core::{Error, Result};

use super::{Interface, root_param_constants, root_signature_from_params, transition};

struct Case {
    inputs: [u32; 3],
    split: u32,
    fused: u32,
    product: u32,
}

const CASES: [Case; 3] = [
    Case {
        inputs: [0x3f80_0001, 0x3f80_0001, 0xbf80_0002],
        split: 0,
        fused: 0x2880_0000,
        product: 0x3f80_0002,
    },
    Case {
        inputs: [0x7f7f_ffff, 0x4000_0000, 0xff7f_ffff],
        split: 0x7f80_0000,
        fused: 0x7f7f_ffff,
        product: 0x7f80_0000,
    },
    Case {
        inputs: [0x3f00_0000, 0xc100_0000, 0x3e00_0000],
        split: 0xc078_0000,
        fused: 0xc078_0000,
        product: 0xc080_0000,
    },
];

const DWORDS: usize = 2 * 2 * CASES.len();
const BYTES: u64 = (DWORDS * size_of::<u32>()) as u64;
const STARTUP_BUDGET: Duration = Duration::from_millis(100);

fn precise_is_better(values: [u32; DWORDS]) -> bool {
    let (pairs, _) = values.as_chunks::<2>();
    let (ordinary, precise) = pairs.split_at(CASES.len());
    let mut improves = false;
    for ((case, &[normal, normal_product]), &[marked, marked_product]) in CASES.iter().zip(ordinary).zip(precise) {
        if (normal != case.split && normal != case.fused)
            || marked != case.fused
            || normal_product != case.product
            || marked_product != case.product
        {
            return false;
        }
        improves |= normal != case.fused;
    }
    improves
}

/// Run once on startup. A worker bounds the caller's wait even when a
/// driver blocks while creating one of the two compute pipelines.
pub(super) fn needs_precise(device: &ID3D12Device, dxil: fn() -> [Vec<u8>; 2]) -> bool {
    let deadline = Instant::now() + STARTUP_BUDGET;
    let device = device.clone();
    let (send, receive) = std::sync::mpsc::sync_channel(1);
    let worker = std::thread::Builder::new()
        .name("fmad-calibration".to_owned())
        .spawn(move || {
            let dxil = dxil();
            if Instant::now() < deadline {
                let observed = read(&device, dxil.each_ref().map(Vec::as_slice), deadline).ok();
                #[cfg(test)]
                measurements::probe_retired(observed.is_some());
                let _ = send.send(observed.is_some_and(precise_is_better));
            }
        });
    if worker.is_err() {
        return false;
    }
    receive
        .recv_timeout(deadline.saturating_duration_since(Instant::now()))
        .unwrap_or(false)
}

fn buffer(
    device: &ID3D12Device,
    heap: D3D12_HEAP_TYPE,
    state: D3D12_RESOURCE_STATES,
    flags: D3D12_RESOURCE_FLAGS,
) -> Result<ID3D12Resource> {
    let mut resource = None;
    // SAFETY: plain allocation of a small committed buffer.
    unsafe {
        device.CreateCommittedResource(
            &D3D12_HEAP_PROPERTIES {
                Type: heap,
                ..Default::default()
            },
            D3D12_HEAP_FLAG_NONE,
            &D3D12_RESOURCE_DESC {
                Flags: flags,
                ..crate::poolheap::buffer_desc(BYTES)
            },
            state,
            None,
            &mut resource,
        )?;
    }
    resource.ok_or_else(Error::empty)
}

fn read(device: &ID3D12Device, shaders: [&[u8]; 2], deadline: Instant) -> Result<[u32; DWORDS]> {
    let root = root_signature_from_params(
        device,
        &[
            root_param_constants(0, 4),
            D3D12_ROOT_PARAMETER {
                ParameterType: D3D12_ROOT_PARAMETER_TYPE_UAV,
                Anonymous: D3D12_ROOT_PARAMETER_0 {
                    Descriptor: D3D12_ROOT_DESCRIPTOR {
                        ShaderRegister: 0,
                        RegisterSpace: 1,
                    },
                },
                ShaderVisibility: D3D12_SHADER_VISIBILITY_ALL,
            },
        ],
    )?;
    // SAFETY: bytecode, the root and resource references outlive their uses.
    unsafe {
        let make = |bytecode: &[u8]| {
            device.CreateComputePipelineState::<ID3D12PipelineState>(&D3D12_COMPUTE_PIPELINE_STATE_DESC {
                pRootSignature: std::mem::transmute_copy(&root),
                CS: D3D12_SHADER_BYTECODE {
                    pShaderBytecode: bytecode.as_ptr().cast(),
                    BytecodeLength: bytecode.len(),
                },
                ..Default::default()
            })
        };
        let psos = [make(shaders[0])?, make(shaders[1])?];
        let result = buffer(
            device,
            D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
            D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,
        )?;
        let readback = buffer(
            device,
            D3D12_HEAP_TYPE_READBACK,
            D3D12_RESOURCE_STATE_COPY_DEST,
            D3D12_RESOURCE_FLAG_NONE,
        )?;
        let kind = D3D12_COMMAND_LIST_TYPE_COMPUTE;
        // A private queue has no dependency on a title's queues.
        let queue: ID3D12CommandQueue = device.CreateCommandQueue(&D3D12_COMMAND_QUEUE_DESC {
            Type: kind,
            ..Default::default()
        })?;
        let fence: ID3D12Fence = device.CreateFence(0, D3D12_FENCE_FLAG_NONE)?;
        let alloc: ID3D12CommandAllocator = device.CreateCommandAllocator(kind)?;
        let list: ID3D12GraphicsCommandList = device.CreateCommandList(0, kind, &alloc, None)?;
        list.SetComputeRootSignature(&root);
        list.SetComputeRootUnorderedAccessView(1, result.GetGPUVirtualAddress());
        for (mode, pso) in psos.iter().enumerate() {
            list.SetPipelineState(pso);
            for (case, trial) in CASES.iter().enumerate() {
                let [a, b, c] = trial.inputs;
                // Each dispatch writes to a distinct pair of dwords.
                let offset = (8 * (mode * CASES.len() + case)) as u32;
                list.SetComputeRoot32BitConstants(0, 4, [a, b, c, offset].as_ptr().cast(), 0);
                list.Dispatch(1, 1, 1);
            }
        }
        list.ResourceBarrier(&[transition(
            &result,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
            D3D12_RESOURCE_STATE_COPY_SOURCE,
        )]);
        list.CopyBufferRegion(&readback, 0, &result, 0, BYTES);
        list.Close()?;
        let command: ID3D12CommandList = list.cast()?;
        if Instant::now() >= deadline {
            return Err(Error::empty());
        }
        #[cfg(test)]
        let _induced_delay = measurements::delay_queue(device, &queue, deadline)?;
        queue.ExecuteCommandLists(&[Some(command)]);
        if let Err(error) = queue.Signal(&fence, 1) {
            if !matches!(fence.GetCompletedValue(), 1 | u64::MAX) && device.GetDeviceRemovedReason().is_ok() {
                // An indeterminate signal after submission may leave the
                // private queue using these objects. Keep them alive.
                std::mem::forget((queue, fence, alloc, list, psos, root, result, readback));
            }
            return Err(error);
        }
        // A null event waits synchronously here, on the worker. The
        // startup caller can return while the worker owns the submission.
        let _ = fence.SetEventOnCompletion(1, HANDLE::default());
        loop {
            match fence.GetCompletedValue() {
                1 => break,
                u64::MAX => return Err(Error::empty()),
                _ => {
                    device.GetDeviceRemovedReason()?;
                    std::thread::sleep(Duration::from_millis(100));
                }
            }
        }
        let mut address = std::ptr::null_mut();
        readback.Map(
            0,
            Some(&D3D12_RANGE {
                Begin: 0,
                End: BYTES as usize,
            }),
            Some(&mut address),
        )?;
        let values = address.cast::<[u32; DWORDS]>().as_ref().copied();
        readback.Unmap(0, Some(&D3D12_RANGE { Begin: 0, End: 0 }));
        values.ok_or_else(Error::empty)
    }
}

#[cfg(test)]
mod measurements {
    use super::*;
    use crate::host::{create, on_wine};
    use std::sync::atomic::{AtomicU32, Ordering};

    static INJECT_DELAY: AtomicU32 = AtomicU32::new(0);

    pub(super) fn delay_queue(
        device: &ID3D12Device,
        queue: &ID3D12CommandQueue,
        deadline: Instant,
    ) -> Result<Option<ID3D12Fence>> {
        if INJECT_DELAY
            .compare_exchange(1, 2, Ordering::AcqRel, Ordering::Acquire)
            .is_err()
        {
            return Ok(None);
        }
        // SAFETY: a private test-only fence, signalled once on a test thread.
        unsafe {
            let fence: ID3D12Fence = device.CreateFence(0, D3D12_FENCE_FLAG_NONE)?;
            let signal = fence.clone();
            let wait = deadline.saturating_duration_since(Instant::now()) + Duration::from_millis(150);
            std::thread::spawn(move || {
                std::thread::sleep(wait);
                signal.Signal(1).unwrap();
            });
            queue.Wait(&fence, 1)?;
            Ok(Some(fence))
        }
    }

    pub(super) fn probe_retired(read: bool) {
        if read {
            let _ = INJECT_DELAY.compare_exchange(2, 3, Ordering::AcqRel, Ordering::Acquire);
        }
    }

    fn emit_shaders() -> [Vec<u8>; 2] {
        [false, true].map(larp_shader::emit::f32_fma_probe)
    }

    fn slow_generation() -> [Vec<u8>; 2] {
        std::thread::sleep(Duration::from_secs(1));
        emit_shaders()
    }

    #[test]
    fn fma_classifier_checks_both_paths_and_only_enables_an_improvement() {
        let split_and_fused = [
            0,
            0x3f80_0002,
            0x7f80_0000,
            0x7f80_0000,
            0xc078_0000,
            0xc080_0000,
            0x2880_0000,
            0x3f80_0002,
            0x7f7f_ffff,
            0x7f80_0000,
            0xc078_0000,
            0xc080_0000,
        ];
        assert!(precise_is_better(split_and_fused));

        let mut fused_and_fused = split_and_fused;
        fused_and_fused[0] = 0x2880_0000;
        fused_and_fused[2] = 0x7f7f_ffff;
        assert!(!precise_is_better(fused_and_fused));

        for (index, split) in [(0, 0), (2, 0x7f80_0000)] {
            let mut one_ordinary_miss = fused_and_fused;
            one_ordinary_miss[index] = split;
            assert!(precise_is_better(one_ordinary_miss));
        }

        for index in [0, 1, 4, 5, 6, 7, 10, 11] {
            let mut corrupt = split_and_fused;
            corrupt[index] ^= 1;
            assert!(!precise_is_better(corrupt), "bad output at word {index}");
        }
    }

    #[test]
    #[ignore = "requires the private synthetic DXIL fixtures and a physical adapter"]
    fn time_fma_calibration() {
        assert!(on_wine());
        let start = Instant::now();
        let host = create().unwrap();
        let host_us = start.elapsed().as_micros();
        // SAFETY: the descriptor is from the live device's own adapter.
        let desc = unsafe { host.adapter.as_ref().unwrap().GetDesc1().unwrap() };
        assert_eq!(desc.Flags & 2, 0);
        let vendor = u32::from_str_radix(&std::env::var("FMA_CALIBRATION_VENDOR").unwrap(), 16).unwrap();
        assert_eq!(desc.VendorId, vendor);
        let expected = std::env::var("FMA_CALIBRATION_ENABLED").map_or(vendor == 0x1002, |value| value == "1");
        println!(
            "CALIBRATION_DEVICE {:04x}:{:04x} WINE HOST_CREATE_US {host_us}",
            desc.VendorId, desc.DeviceId
        );
        let n = std::env::var("FMA_CALIBRATION_ITERATIONS")
            .ok()
            .map_or(1, |s| s.parse::<u32>().unwrap());
        for i in 0..n {
            let start = Instant::now();
            let enables = needs_precise(&host.device, emit_shaders);
            assert_eq!(enables, expected);
            println!(
                "STARTUP_CALIBRATION_US {i} {} ENABLED {enables}",
                start.elapsed().as_micros()
            );
        }
        let dxil = emit_shaders();
        let values = read(
            &host.device,
            dxil.each_ref().map(Vec::as_slice),
            Instant::now() + STARTUP_BUDGET,
        )
        .unwrap();
        assert_eq!(precise_is_better(values), expected);
        println!("CALIBRATION_DWORDS {values:08x?}");
        if std::env::var_os("FMA_CALIBRATION_DEADLINE").is_some() {
            let start = Instant::now();
            assert!(!needs_precise(&host.device, slow_generation));
            let waited = start.elapsed();
            assert!(waited < Duration::from_millis(350));
            println!("SLOW_GENERATOR_FELL_BACK_US {}", waited.as_micros());
            INJECT_DELAY.store(1, Ordering::Release);
            let start = Instant::now();
            assert!(!needs_precise(&host.device, emit_shaders));
            let waited = start.elapsed();
            assert!(waited < Duration::from_millis(220));
            assert_eq!(
                INJECT_DELAY.load(Ordering::Acquire),
                2,
                "probe queued and still awaiting its fence"
            );
            while INJECT_DELAY.load(Ordering::Acquire) == 2 && start.elapsed() < Duration::from_secs(2) {
                std::thread::sleep(Duration::from_millis(10));
            }
            assert_eq!(
                INJECT_DELAY.load(Ordering::Acquire),
                3,
                "probe worker retired its submission"
            );
            println!(
                "DELAYED_FENCE_FELL_BACK_US {} WORKER_RETIRED_US {}",
                waited.as_micros(),
                start.elapsed().as_micros()
            );
        }
        if let Some(folder) = std::env::var_os("FMA_CALIBRATION_DUMP_DXIL") {
            let folder = std::path::PathBuf::from(folder);
            for (name, bytes) in ["ordinary.dxil", "precise.dxil"].into_iter().zip(dxil) {
                std::fs::write(folder.join(name), bytes).unwrap();
            }
        }
    }
}
