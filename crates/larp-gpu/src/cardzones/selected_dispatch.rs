//! Individually bracket a selected host dispatch and read the pair when its flight lands.

mod batch;

use super::{OnList, Stamps, stamps};
use batch::{Batch, Ledger, QUERIES, Queue, WindowText};
use std::num::NonZeroU64;
use std::sync::{LazyLock, Mutex, MutexGuard, OnceLock};
use windows::Win32::Graphics::Direct3D12::{D3D12_QUERY_TYPE_TIMESTAMP, ID3D12GraphicsCommandList};

/// The guest identity that selects the direct host calls timed by this build.
pub(crate) const PROGRAM: &str = "0aa7934094794dbf";

static LEDGER: LazyLock<Mutex<Ledger>> = LazyLock::new(|| Mutex::new(Ledger::default()));

fn ledger() -> MutexGuard<'static, Ledger> {
    LEDGER.lock().unwrap_or_else(|e| e.into_inner())
}

/// Per command-list recording, kept alive by the same flight as the list.
#[derive(Default)]
pub(super) struct List {
    stamps: Option<Stamps>,
    allocation_tried: bool,
    batch: Batch,
}

impl List {
    /// Drop unresolved pairs while retaining the allocation for this list's next use.
    pub(super) fn reset(&mut self) {
        // List state may take the ledger lock. The reporter never acquires list state.
        if let Some((recording, was_closed)) = self.batch.reset() {
            ledger().abandon(recording, was_closed);
        }
        self.allocation_tried = self.stamps.is_some();
    }
}

impl Drop for List {
    fn drop(&mut self) {
        self.reset();
    }
}

/// Runs one direct dispatch, with two timestamps when this list has room.
pub(crate) fn record(
    list: &ID3D12GraphicsCommandList,
    zones: &OnList,
    groups: [u32; 3],
    dispatch: impl FnOnce(),
) {
    if crate::host::late() {
        record_with_allocation(list, zones, groups, || stamps(QUERIES), dispatch);
    } else {
        dispatch();
    }
}

fn record_with_allocation(
    list: &ID3D12GraphicsCommandList,
    zones: &OnList,
    groups: [u32; 3],
    allocate: impl FnOnce() -> Option<Stamps>,
    dispatch: impl FnOnce(),
) {
    let pair = {
        let mut m = zones.marks();
        if m.selected.batch.open() && !m.selected.allocation_tried {
            m.selected.allocation_tried = true;
            // Only the list's recording thread can reach its dispatch or close.
            // Device calls are outside both the marks and the ledger locks.
            drop(m);
            let buffer = allocate();
            m = zones.marks();
            m.selected.stamps = buffer;
        }
        let state = &mut m.selected;
        let allocated = state.stamps.is_some();
        state.batch.reserve(groups, allocated).and_then(|first| {
            state
                .stamps
                .as_ref()
                .map(|buffer| (buffer.heap.clone(), first))
        })
    };
    if let Some((heap, first)) = pair {
        batch::bracket(
            first,
            |index| {
                // SAFETY: the open list owns this heap until its flight lands.
                // Both indices are within its heap, reserved together.
                unsafe { list.EndQuery(&heap, D3D12_QUERY_TYPE_TIMESTAMP, index) };
            },
            dispatch,
        );
    } else {
        dispatch();
    }
}

/// On close, resolve the complete pairs using the list's normal retirement.
pub(crate) fn close(list: &ID3D12GraphicsCommandList, zones: &OnList) {
    let (recording, heap_and_buffer) = {
        let mut m = zones.marks();
        let state = &mut m.selected;
        let Some(recording) = state.batch.seal() else {
            return;
        };
        let storage = state
            .stamps
            .as_ref()
            .map(|s| (s.heap.clone(), s.back.clone()));
        (recording, storage)
    };
    if let Some((heap, buffer)) = heap_and_buffer.filter(|_| recording.pairs != 0) {
        // SAFETY: this open list wrote both queries for each reserved pair.
        // Its mapped buffer is at least the size of the query heap in u64 words.
        unsafe {
            list.ResolveQueryData(
                &heap,
                D3D12_QUERY_TYPE_TIMESTAMP,
                0,
                recording.pairs * 2,
                &buffer,
                0,
            )
        };
    }
    ledger().close(recording);
}

fn queue_frequency(queue: usize) -> Option<NonZeroU64> {
    static CLOCKS: [OnceLock<NonZeroU64>; 2] = [const { OnceLock::new() }; 2];
    let clock = CLOCKS.get(queue)?;
    if let Some(hz) = clock.get() {
        return Some(*hz);
    }
    let hz = crate::host::host_if_initialized()?.queue_timestamp_frequency(queue)?;
    let hz = NonZeroU64::new(hz)?;
    let _ = clock.set(hz);
    Some(hz)
}

/// Collect pairs after the host queue's completion fence covered this flight.
/// Ask for later references only on the first landing of a recorded batch.
pub(crate) fn landed(queue: usize, zones: &OnList, extra_executions: impl FnOnce() -> usize) {
    if !zones.marks().selected.batch.can_land() {
        return;
    }
    let kind = match queue {
        crate::queues::GRAPHICS => Queue::Graphics,
        crate::queues::COMPUTE => Queue::Compute,
        _ => return,
    };
    let extra = extra_executions();
    let hz = if extra == 0 {
        queue_frequency(queue)
    } else {
        None
    };
    landed_with_clock(kind, zones, hz, extra);
}

fn landed_with_clock(
    queue: Queue,
    zones: &OnList,
    hz: Option<NonZeroU64>,
    extra_executions: usize,
) {
    let mut m = zones.marks();
    let state = &mut m.selected;
    let Some(recording) = state.batch.land() else {
        return;
    };
    if extra_executions != 0 {
        // Publish both the abandoned pairs and repeat count in one ledger update.
        // A report must never see timings from an overwritten query buffer.
        ledger().discard_repeated(recording, extra_executions);
        return;
    }
    let groups = &state.batch.groups;
    let needed = groups.len() * 2;
    let ticks = state
        .stamps
        .as_ref()
        .filter(|s| needed <= s.count as usize)
        .map_or(&[][..], |s| {
            // SAFETY: the list is closed and its owning flight's fence
            // has completed its query resolves. The list still owns
            // the mapped buffer, with enough space for every pair.
            unsafe { std::slice::from_raw_parts(s.at, needed) }
        });
    ledger().land(queue, groups, ticks, hz);
}

/// Emit elapsed pairs and cumulative coverage independently of the ordinary GPU zones.
pub(super) fn report() {
    if !crate::host::late() {
        return;
    }
    let (window, totals, rows) = {
        let mut run = ledger();
        run.windows += 1;
        (run.windows, run.totals, std::mem::take(&mut run.rows))
    };
    tracing::info!(
        "{}",
        WindowText {
            program: PROGRAM,
            window,
            totals,
            rows: &rows
        }
    );
}
