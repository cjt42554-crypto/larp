//! Isolated D3D12 dispatch and timestamp checks. Use one test process per adapter.

use super::{
    OnList, QUERIES, Queue, batch, close, landed_with_clock, ledger, record_with_allocation,
};
use std::{
    mem::ManuallyDrop,
    num::NonZeroU64,
    time::{Duration, Instant},
};
use windows::Win32::Graphics::{
    Direct3D::D3D_FEATURE_LEVEL_12_0,
    Direct3D12::*,
    Dxgi::{
        Common::DXGI_SAMPLE_DESC, CreateDXGIFactory2, DXGI_ADAPTER_FLAG_SOFTWARE,
        DXGI_CREATE_FACTORY_FLAGS, IDXGIAdapter1, IDXGIFactory4,
    },
};
use windows::core::Interface;

const WORDS: u32 = batch::PAIRS + 3;
const BYTES: u64 = (WORDS as u64 + 1) * 4;
const _: () = assert!(WORDS <= 255);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Scenario {
    Full,
    Overflow,
    Unavailable,
    Replay,
}

fn emit_window() {
    let old_window = ledger().windows;
    super::report();
    let run = ledger();
    assert_eq!(run.windows, old_window + 1);
    assert!(run.rows.is_empty());
}

fn label(i: u32, kind: Queue, turn: usize) -> u32 {
    let [x, y, z] = dimensions(i);
    i | (x - 1) << 8
        | (y - 1) << 10
        | (z - 1) << 12
        | (turn as u32) << 13
        | (u32::from(kind == Queue::Compute)) << 14
}

fn device() -> windows::core::Result<Option<ID3D12Device>> {
    let mut result: Option<ID3D12Device> = None;
    // SAFETY: DXGI initializes the local out parameters. The returned adapter
    // is identified by the device's own LUID, without trusting its enumeration order.
    unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0))?;
        D3D12CreateDevice(None, D3D_FEATURE_LEVEL_12_0, &mut result)?;
        let Some(device) = result else {
            return Ok(None);
        };
        let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(device.GetAdapterLuid())?;
        let desc = adapter.GetDesc1()?;
        if desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32 != 0 {
            return Ok(None);
        }
        println!("ADAPTER {:04x}:{:04x}", desc.VendorId, desc.DeviceId);
        Ok(Some(device))
    }
}

fn program(
    device: &ID3D12Device,
) -> windows::core::Result<(ID3D12RootSignature, ID3D12PipelineState)> {
    let bytecode = include_bytes!("counter.dxil");
    // SAFETY: DXC compiled the signature and shader from one source with the
    // same two root parameters. Both byte slices live for the entire process.
    let root: ID3D12RootSignature =
        unsafe { device.CreateRootSignature(0, include_bytes!("counter.root"))? };
    let desc = D3D12_COMPUTE_PIPELINE_STATE_DESC {
        pRootSignature: ManuallyDrop::new(Some(root.clone())),
        CS: D3D12_SHADER_BYTECODE {
            pShaderBytecode: bytecode.as_ptr().cast(),
            BytecodeLength: bytecode.len(),
        },
        ..Default::default()
    };
    // SAFETY: the description holds the live root for the duration of the call.
    let pipeline = unsafe { device.CreateComputePipelineState(&desc) };
    drop(ManuallyDrop::into_inner(desc.pRootSignature));
    Ok((root, pipeline?))
}

fn buffer(device: &ID3D12Device, readback: bool) -> windows::core::Result<ID3D12Resource> {
    let (ty, flags, state) = if readback {
        (
            D3D12_HEAP_TYPE_READBACK,
            D3D12_RESOURCE_FLAG_NONE,
            D3D12_RESOURCE_STATE_COPY_DEST,
        )
    } else {
        (
            D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
        )
    };
    let heap = D3D12_HEAP_PROPERTIES {
        Type: ty,
        ..Default::default()
    };
    let desc = D3D12_RESOURCE_DESC {
        Dimension: D3D12_RESOURCE_DIMENSION_BUFFER,
        Width: BYTES,
        Height: 1,
        DepthOrArraySize: 1,
        MipLevels: 1,
        SampleDesc: DXGI_SAMPLE_DESC {
            Count: 1,
            Quality: 0,
        },
        Layout: D3D12_TEXTURE_LAYOUT_ROW_MAJOR,
        Flags: flags,
        ..Default::default()
    };
    let mut result = None;
    // SAFETY: a plain buffer, valid initial state for this heap and a local out pointer.
    unsafe {
        device.CreateCommittedResource(
            &heap,
            D3D12_HEAP_FLAG_NONE,
            &desc,
            state,
            None,
            &mut result,
        )?;
    }
    result.ok_or_else(windows::core::Error::empty)
}

fn dimensions(i: u32) -> [u32; 3] {
    [1 + i % 4, 1 + (i / 4) % 3, 1 + (i / 12) % 2]
}

fn run_queue(
    device: &ID3D12Device,
    root: &ID3D12RootSignature,
    pipeline: &ID3D12PipelineState,
    kind: Queue,
    scenario: Scenario,
) -> windows::core::Result<()> {
    let ty = match kind {
        Queue::Graphics => D3D12_COMMAND_LIST_TYPE_DIRECT,
        Queue::Compute => crate::queues::COMPUTE_TYPE,
    };
    // SAFETY: the queue, allocator, lists and fence all use this device and
    // the same command-list type. No allocator is reset before completion.
    let (queue, hz, fence) = unsafe {
        let queue: ID3D12CommandQueue = device.CreateCommandQueue(&D3D12_COMMAND_QUEUE_DESC {
            Type: ty,
            ..Default::default()
        })?;
        let fence: ID3D12Fence = device.CreateFence(0, D3D12_FENCE_FLAG_NONE)?;
        let hz = NonZeroU64::new(queue.GetTimestampFrequency()?).expect("queue clock is nonzero");
        (queue, hz, fence)
    };
    let zones = OnList::default();
    let first = match scenario {
        Scenario::Full => batch::PAIRS,
        Scenario::Overflow => WORDS,
        Scenario::Unavailable => 6,
        Scenario::Replay => 7,
    };
    for (turn, count) in [first, 5].into_iter().enumerate() {
        let omit_buffer = scenario == Scenario::Unavailable && turn == 0;
        let replay = scenario == Scenario::Replay && turn == 0;
        let omit_clock = scenario == Scenario::Unavailable && turn == 1;
        zones.reset();
        let output = buffer(device, false)?;
        let copy = buffer(device, true)?;
        // SAFETY: all objects use this device. A fresh list starts open and
        // its UAV references an aligned, live buffer with WORDS + 1 u32 elements.
        let (allocator, list) = unsafe {
            let allocator: ID3D12CommandAllocator = device.CreateCommandAllocator(ty)?;
            let list: ID3D12GraphicsCommandList =
                device.CreateCommandList(0, ty, &allocator, pipeline)?;
            list.SetComputeRootSignature(root);
            list.SetComputeRootUnorderedAccessView(1, output.GetGPUVirtualAddress());
            (allocator, list)
        };
        let old = ledger().totals;
        assert!(ledger().rows.is_empty());
        let mut allocations = 0;
        for i in 0..count {
            let groups = dimensions(i);
            // SAFETY: root parameter zero has one u32. Each dispatch writes
            // just its own slot i, and i < count <= WORDS.
            unsafe { list.SetComputeRoot32BitConstant(0, label(i, kind, turn), 0) };
            let dispatch = || {
                // SAFETY: a bound compute pipeline on a live open list with
                // root constants and a valid UAV, disjoint writes per dispatch.
                unsafe { list.Dispatch(groups[0], groups[1], groups[2]) }
            };
            if i == 0 {
                // The standalone fixture owns its physical device. Supply this
                // device for the optional first allocation of each recording.
                record_with_allocation(
                    &list,
                    &zones,
                    groups,
                    || {
                        allocations += 1;
                        if omit_buffer {
                            None
                        } else {
                            super::super::stamps_on(device, QUERIES)
                        }
                    },
                    dispatch,
                );
            } else {
                super::record(&list, &zones, groups, dispatch);
            }
        }
        // SAFETY: the untimed control writes its own additional word. It must
        // execute without contributing a timestamp or any missing-pair count.
        let [x, y, z] = dimensions(count);
        unsafe {
            list.SetComputeRoot32BitConstant(0, label(count, kind, turn), 0);
            list.Dispatch(x, y, z);
        }
        assert_eq!(
            allocations,
            usize::from(turn == 0 || scenario == Scenario::Unavailable),
            "query buffers are reused on reset"
        );
        close(&list, &zones);
        let reserved = if omit_buffer {
            0
        } else {
            count.min(batch::PAIRS)
        };
        let pairs = if omit_clock || replay { 0 } else { reserved };
        let missing = u64::from(count - pairs);
        {
            let l = ledger();
            assert_eq!(
                l.rows.len(),
                0,
                "a recording cannot have landed before submission"
            );
            assert_eq!(l.totals.pending, old.pending + u64::from(reserved));
            assert_eq!(
                l.totals.capacity_lost,
                old.capacity_lost + u64::from(count.saturating_sub(batch::PAIRS))
            );
            assert_eq!(l.totals.observed, old.observed + u64::from(count));
        }
        emit_window();
        let mut previous_tick = None;
        // SAFETY: the barrier orders every UAV write before the bounded copy.
        // All submitted resources and the list's query heap stay live through
        // the signal and wait. The test runner uses a dedicated process.
        unsafe {
            list.ResourceBarrier(&[crate::host::transition(
                &output,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                D3D12_RESOURCE_STATE_COPY_SOURCE,
            )]);
            list.CopyBufferRegion(&copy, 0, &output, 0, u64::from(count + 1) * 4);
            // Restore the buffer state before the same recording is reused.
            list.ResourceBarrier(&[crate::host::transition(
                &output,
                D3D12_RESOURCE_STATE_COPY_SOURCE,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
            )]);
            list.Close()?;
            let commands: ID3D12CommandList = list.cast()?;
            // Separate submissions with explicit completion. Never resubmit
            // the command list while its previous execution is in flight.
            for attempt in 0..=u64::from(replay) {
                let ready = 2 * turn as u64 + attempt + 1;
                queue.ExecuteCommandLists(&[Some(commands.clone())]);
                let deadline = Instant::now() + Duration::from_secs(20);
                if queue.Signal(&fence, ready).is_err() {
                    eprintln!("The queue signal failed while work was in flight");
                    std::process::exit(2);
                }
                loop {
                    let value = fence.GetCompletedValue();
                    if value == u64::MAX || Instant::now() >= deadline {
                        eprintln!(
                            "The adapter was removed or the queue did not retire in 20 seconds"
                        );
                        std::process::exit(2);
                    }
                    if value >= ready {
                        break;
                    }
                    std::thread::yield_now();
                }
                if replay {
                    // SAFETY: the test's completed fence covers the resolve. The
                    // recording reserved seven pairs and the heap stays alive.
                    let first = {
                        let marks = zones.marks();
                        let stamps = marks.selected.stamps.as_ref().expect("query storage");
                        *stamps.at
                    };
                    if let Some(old_tick) = previous_tick {
                        assert!(first > old_tick, "the repeated resolve did not advance");
                    }
                    previous_tick = Some(first);
                }
            }
        }
        drop(allocator);
        landed_with_clock(
            kind,
            &zones,
            (!omit_clock).then_some(hz),
            usize::from(replay),
        );
        let mut at = std::ptr::null_mut();
        // SAFETY: the fence covers the copy, this heap is CPU readable,
        // and only the count + 1 words just written are read before unmapping.
        unsafe {
            copy.Map(0, None, Some(&mut at))?;
            assert!(!at.is_null());
            let values = std::slice::from_raw_parts(at.cast::<u32>(), count as usize + 1).to_vec();
            copy.Unmap(0, None);
            for (i, word) in values.into_iter().enumerate() {
                assert_eq!(
                    word,
                    0xcafe0000 | label(i as u32, kind, turn),
                    "missing dispatch output at {i}"
                );
            }
        }
        let values = {
            let l = ledger();
            assert_eq!(l.totals.pending, old.pending);
            assert_eq!(l.totals.exported - old.exported, u64::from(pairs));
            assert_eq!(l.totals.invalid + l.totals.export_lost, 0);
            assert_eq!(
                l.totals.clock_lost - old.clock_lost,
                if omit_clock { missing } else { 0 }
            );
            assert_eq!(
                l.totals.allocation_lost - old.allocation_lost,
                if omit_buffer { missing } else { 0 }
            );
            assert_eq!(
                l.totals.abandoned - old.abandoned,
                if replay { missing } else { 0 }
            );
            assert_eq!(
                l.totals.repeats - old.repeats,
                if replay { u64::from(count) } else { 0 }
            );
            l.rows.clone()
        };
        assert_eq!(values.len(), pairs as usize);
        for (i, row) in values.iter().enumerate() {
            assert_eq!(row.queue, kind);
            assert_eq!(row.hz, hz);
            assert_eq!(row.groups, dimensions(i as u32));
            assert!(row.end >= row.begin, "inverted timestamps at {i}");
        }
        let positive = values.iter().filter(|row| row.end > row.begin).count();
        assert!(
            pairs == 0 || positive > 0,
            "no measured interval in the recording"
        );
        if replay {
            // Snapshot before the second callback. No partial result can be
            // mistaken for a complete window, even at this precise point.
            emit_window();
            landed_with_clock(kind, &zones, Some(hz), 0);
            let l = ledger();
            assert_eq!(l.rows.len(), pairs as usize, "duplicate readback exported");
            assert_eq!(l.totals.repeats - old.repeats, u64::from(count));
        }
        emit_window();
        println!(
            "RESULT {} {turn} {count} {pairs} {missing} {positive} {hz} {allocations}",
            kind.name()
        );
    }
    Ok(())
}

fn run(scenario: Scenario) {
    larp_core::logging::init();
    assert!(
        crate::host::late(),
        "disable LARP_GPU_TIMING for asynchronous landing"
    );
    let device = device()
        .expect("D3D12 device initialization")
        .expect("requires a D3D12 hardware adapter");
    let (root, pipeline) = program(&device).expect("compile the synthetic compute pipeline");
    *ledger() = batch::Ledger::default();
    for kind in [Queue::Graphics, Queue::Compute] {
        run_queue(&device, &root, &pipeline, kind, scenario).expect("submit and retire one queue");
    }
    let totals = ledger().totals;
    let expected = match scenario {
        Scenario::Full => (2 * u64::from(batch::PAIRS + 5), 0, 0, 0, 0),
        Scenario::Overflow => (2 * u64::from(WORDS + 5), 6, 0, 0, 0),
        Scenario::Replay => (24, 0, 0, 0, 14),
        Scenario::Unavailable => (22, 0, 12, 10, 0),
    };
    assert_eq!(
        (
            totals.observed,
            totals.capacity_lost,
            totals.allocation_lost,
            totals.clock_lost,
            totals.repeats
        ),
        expected
    );
    assert_eq!(
        totals.exported
            + totals.capacity_lost
            + totals.allocation_lost
            + totals.clock_lost
            + totals.abandoned,
        totals.observed
    );
    assert_eq!(totals.pending, 0);
    println!(
        "HARDWARE_OK scenario={scenario:?} observed={} controls=4 exported={} capacity_lost={} abandoned={} allocation_lost={} clock_lost={} pending={} repeats={}",
        totals.observed,
        totals.exported,
        totals.capacity_lost,
        totals.abandoned,
        totals.allocation_lost,
        totals.clock_lost,
        totals.pending,
        totals.repeats
    );
}

#[test]
#[ignore = "run separately on a D3D12 hardware adapter"]
fn full() {
    run(Scenario::Full);
}

#[test]
#[ignore = "run separately on a D3D12 hardware adapter"]
fn overflow() {
    run(Scenario::Overflow);
}

#[test]
#[ignore = "run separately on a D3D12 hardware adapter"]
fn unavailable() {
    run(Scenario::Unavailable);
}

#[test]
#[ignore = "run separately on a D3D12 hardware adapter"]
fn replay() {
    run(Scenario::Replay);
}
