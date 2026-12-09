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
pub(super) fn needs_precise(device: &ID3D12Device) -> bool {
    let deadline = Instant::now() + STARTUP_BUDGET;
    let device = device.clone();
    let (send, receive) = std::sync::mpsc::sync_channel(1);
    let worker = std::thread::Builder::new()
        .name("fmad-calibration".to_owned())
        .spawn(move || {
            let dxil = [false, true].map(larp_shader::emit::f32_fma_probe);
            if Instant::now() < deadline {
                let observed = read(&device, dxil.each_ref().map(Vec::as_slice), deadline).ok();
                let _ = send.send(Instant::now() < deadline && observed.is_some_and(precise_is_better));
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
mod tests {
    use super::*;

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
}
