//! One opt-in compute dispatch per selected program. Each recording owns a
//! private counter buffer and a copy which the submission retire path reads.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Mutex, OnceLock};

use larp_shader::emit::fp16_wave_probe::{
    BUFFER_BYTES, CAPACITY, HEADER_BYTES, PROGRAMS, histogram,
};
use windows::Win32::Graphics::Direct3D12::{
    D3D12_RANGE, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_COPY_DEST,
    D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, ID3D12Resource,
};

use crate::host::{HostList, host, transition};
use crate::hostmem::Pool;
use crate::pipeline::host::HostPipeline;

const BYTES: u64 = BUFFER_BYTES as u64;
const HEADER: u64 = HEADER_BYTES as u64;
static ATTEMPTED: [AtomicBool; PROGRAMS.len()] = [const { AtomicBool::new(false) }; PROGRAMS.len()];
static SKIPPED_SHAPE: [AtomicBool; PROGRAMS.len()] =
    [const { AtomicBool::new(false) }; PROGRAMS.len()];

fn on() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    *ON.get_or_init(|| {
        let enabled = larp_core::switch::on("LARP_FP16_WAVE_CAPTURE");
        if enabled {
            tracing::info!(
                "FP16 wave capture: one eligible direct dispatch per selected compute program"
            );
        }
        enabled
    })
}

/// Route one eligible dispatch through the probe's own PSO. When anything
/// needed for that route is missing, keep using the ordinary PSO.
pub(crate) fn try_dispatch(
    ordinary: &HostPipeline,
    list: &HostList,
    groups: impl FnOnce() -> [u32; 3],
    bind: impl FnOnce(&HostPipeline) -> bool,
) -> bool {
    if !on() {
        return false;
    }
    let Some(stage) = ordinary.stages.first() else {
        return false;
    };
    let program = u64::from_str_radix(&stage.shader.hash, 16).ok();
    let Some(index) = PROGRAMS.iter().position(|&id| Some(id) == program) else {
        return false;
    };
    if ATTEMPTED[index].load(Ordering::Relaxed) || list.fp16_capture.has_window() {
        return false;
    }
    let hash = PROGRAMS[index];
    let groups = groups();
    let miss = |reason: &str| {
        tracing::warn!(
            program = format_args!("{hash:016x}"),
            list = list.id(),
            ?groups,
            status = "not-recorded",
            reason,
            "FP16 wave capture missing"
        )
    };
    if groups.contains(&0) || groups.iter().any(|&groups| groups > crate::indirect::PART) {
        if !SKIPPED_SHAPE[index].swap(true, Ordering::Relaxed) {
            miss("dispatch has zero groups or requires a split");
        }
        return false;
    }
    if ATTEMPTED[index].swap(true, Ordering::Relaxed) {
        return false;
    }
    let pipeline = match ordinary.fp16_capture() {
        Ok(pipeline) => pipeline,
        Err(reason) => {
            miss(reason);
            return false;
        }
    };
    let Some(param) = pipeline.fp16_capture_param else {
        miss("diagnostic root parameter missing");
        return false;
    };
    let Some(window) = Window::new(index, list.id(), groups) else {
        miss("diagnostic buffers unavailable");
        return false;
    };
    if !bind(&pipeline) {
        miss("diagnostic dispatch bindings unavailable");
        return false;
    }
    list.fp16_capture.record(list, window, param);
    true
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Submission {
    queue: usize,
    number: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Retirement {
    Read(Submission),
    Repeated(Submission),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Phase {
    Recording,
    Closed,
    Submitted(Submission),
    Repeated(Submission),
    Finished,
}

impl Phase {
    fn submitted(&mut self, queue: usize, submission: u64) {
        *self = match *self {
            Self::Closed => Self::Submitted(Submission {
                queue,
                number: submission,
            }),
            Self::Submitted(first) => Self::Repeated(first),
            phase => phase,
        };
    }

    fn retire(&mut self) -> Option<Retirement> {
        let retired = match *self {
            Self::Submitted(submission) => Retirement::Read(submission),
            Self::Repeated(first) => Retirement::Repeated(first),
            _ => return None,
        };
        *self = Self::Finished;
        Some(retired)
    }

    fn abandonment(self) -> Option<(&'static str, Option<Submission>)> {
        match self {
            Self::Recording => Some(("recording", None)),
            Self::Closed => Some(("closed-never-submitted", None)),
            Self::Submitted(submission) => Some(("submitted-unretired", Some(submission))),
            Self::Repeated(first) => Some(("repeated", Some(first))),
            Self::Finished => None,
        }
    }
}

fn check_snapshot_program(
    index: usize,
    sites: impl Iterator<Item = u32>,
) -> Result<(), &'static str> {
    let mut sites = sites.peekable();
    if sites.peek().is_none() {
        return Err("empty snapshot");
    }
    if sites.any(|site| site >> 28 != index as u32) {
        return Err("snapshot program mismatch");
    }
    Ok(())
}

struct Window {
    index: usize,
    list: u64,
    groups: [u32; 3],
    phase: Phase,
    gpu: ID3D12Resource,
    back: ID3D12Resource,
    zeros: ID3D12Resource,
}

impl Window {
    fn new(index: usize, list: u64, groups: [u32; 3]) -> Option<Self> {
        let host = host()?;
        let gpu = host.uav_buffer(Pool::Diagnostics, BYTES)?;
        let back = host.read_back_buffer(Pool::Diagnostics, BYTES)?;
        let (zeros, mapped) = host.upload_buffer(Pool::Diagnostics, HEADER)?;
        if mapped.is_null() {
            return None;
        }
        // SAFETY: the private upload is mapped for HEADER bytes, and no
        // recorded command references it until after it is unmapped.
        unsafe {
            mapped.write_bytes(0, HEADER as usize);
            zeros.Unmap(
                0,
                Some(&D3D12_RANGE {
                    Begin: 0,
                    End: HEADER as usize,
                }),
            );
        }
        Some(Self {
            index,
            list,
            groups,
            phase: Phase::Recording,
            gpu,
            back,
            zeros,
        })
    }

    fn missing(&self, status: &str, reason: &'static str, submitted: Option<Submission>) {
        let hash = PROGRAMS[self.index];
        tracing::warn!(
            program = format_args!("{hash:016x}"),
            list = self.list,
            groups = ?self.groups,
            queue = submitted.map(|id| id.queue),
            submission = submitted.map(|id| id.number),
            status,
            reason,
            "FP16 wave capture missing"
        );
    }

    fn abandon(&self, reason: &'static str) {
        if let Some((status, submitted)) = self.phase.abandonment() {
            self.missing(status, reason, submitted);
        }
    }

    fn read(&self, submitted: Submission) {
        let missing = |reason| self.missing("retired", reason, Some(submitted));
        let mut mapped = std::ptr::null_mut();
        let range = D3D12_RANGE {
            Begin: 0,
            End: BYTES as usize,
        };
        // SAFETY: called by the retirement path after the owning queue's
        // fence. The list holds the full copy until the read has finished.
        let snapshot = unsafe {
            if self.back.Map(0, Some(&range), Some(&mut mapped)).is_err() || mapped.is_null() {
                missing("readback map failed");
                return;
            }
            let ptr = mapped.cast::<u32>();
            let count = ptr.read();
            let words = HEADER as usize / 4 + count.min(CAPACITY) as usize * 4;
            let data = histogram(std::slice::from_raw_parts(ptr, words));
            self.back.Unmap(0, Some(&D3D12_RANGE { Begin: 0, End: 0 }));
            data
        };
        let counts = match snapshot {
            Ok(counts) => counts,
            Err(error) => {
                missing(error);
                return;
            }
        };
        if let Err(reason) =
            check_snapshot_program(self.index, counts.keys().map(|record| record[0]))
        {
            missing(reason);
            return;
        }

        use std::fmt::Write;
        let hash = PROGRAMS[self.index];
        let mut rows = String::from("byte_offset,op,wave_width,active_lanes,predicate_hits,waves");
        let visits: u32 = counts.values().copied().sum();
        for ([site, width, active, hits], waves) in counts {
            let op = ["fma", "fmac", "packed-low", "packed-high"][((site >> 26) & 3) as usize];
            let offset = site & 0x03ff_ffff;
            let _ = write!(rows, "\n{offset:#x},{op},{width},{active},{hits},{waves}");
        }
        tracing::info!(
            program = format_args!("{hash:016x}"),
            list = self.list,
            groups = ?self.groups,
            queue = submitted.queue,
            submission = submitted.number,
            visits,
            wave_histogram = %rows,
            "FP16 wave capture complete"
        );
    }
}

/// The window belongs to the recording, including while a detached list is
/// waiting for its queue or fence. Its GPU addresses survive closed-list replay.
#[derive(Default)]
pub(crate) struct OnList(Mutex<Option<Window>>);

impl OnList {
    fn slot(&self) -> std::sync::MutexGuard<'_, Option<Window>> {
        self.0.lock().unwrap_or_else(|error| error.into_inner())
    }

    fn has_window(&self) -> bool {
        self.slot().is_some()
    }

    fn record(&self, list: &HostList, window: Window, param: u32) {
        let mut slot = self.slot();
        // A recording is held behind its one draw state lock, and each
        // list is moved out of the title's list on asynchronous submission.
        assert!(slot.is_none());
        // SAFETY: the list is open, the scratch is in COMMON on each run,
        // and the resources are kept by this recording.
        unsafe {
            list.list.ResourceBarrier(&[transition(
                &window.gpu,
                D3D12_RESOURCE_STATE_COMMON,
                D3D12_RESOURCE_STATE_COPY_DEST,
            )]);
            list.list
                .CopyBufferRegion(&window.gpu, 0, &window.zeros, 0, HEADER);
            list.list.ResourceBarrier(&[transition(
                &window.gpu,
                D3D12_RESOURCE_STATE_COPY_DEST,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
            )]);
            list.list
                .SetComputeRootUnorderedAccessView(param, window.gpu.GetGPUVirtualAddress());
        }
        list.noted_barrier();
        *slot = Some(window);
    }

    pub(crate) fn close(&self, list: &HostList) {
        if !on() {
            return;
        }
        let mut slot = self.slot();
        let Some(window) = slot.as_mut().filter(|w| w.phase == Phase::Recording) else {
            return;
        };
        // SAFETY: this list owns the resources and the dispatch precedes the
        // copy. The last barrier makes repeating the recording well-defined.
        unsafe {
            list.list.ResourceBarrier(&[transition(
                &window.gpu,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                D3D12_RESOURCE_STATE_COPY_SOURCE,
            )]);
            list.list
                .CopyBufferRegion(&window.back, 0, &window.gpu, 0, BYTES);
            list.list.ResourceBarrier(&[transition(
                &window.gpu,
                D3D12_RESOURCE_STATE_COPY_SOURCE,
                D3D12_RESOURCE_STATE_COMMON,
            )]);
        }
        window.phase = Phase::Closed;
    }

    pub(crate) fn submitted(&self, queue: usize, submission: u64) {
        if on()
            && let Some(window) = self.slot().as_mut()
        {
            window.phase.submitted(queue, submission);
        }
    }

    pub(crate) fn landed(&self) {
        if !on() {
            return;
        }
        let mut slot = self.slot();
        if let Some(window) = slot.as_mut() {
            match window.phase.retire() {
                Some(Retirement::Read(submission)) => window.read(submission),
                Some(Retirement::Repeated(first)) => {
                    window.missing(
                        "repeated",
                        "recording repeated before retirement",
                        Some(first),
                    );
                }
                None => {}
            }
        }
    }

    pub(crate) fn clear(&self) {
        if on()
            && let Some(window) = self.slot().take()
        {
            window.abandon("recording discarded");
        }
    }
}

impl Drop for OnList {
    fn drop(&mut self) {
        if let Some(window) = self
            .0
            .get_mut()
            .unwrap_or_else(|error| error.into_inner())
            .as_ref()
        {
            window.abandon("recording dropped");
        }
    }
}

#[cfg(test)]
mod tests {
    use super::{Phase, Retirement, Submission, check_snapshot_program};

    #[test]
    fn independent_windows_retire_once_and_in_either_order() {
        let [mut first, mut other] = [Phase::Closed; 2];
        assert_eq!(first.retire(), None);
        first.submitted(0, 8);
        other.submitted(1, 9);
        assert_eq!(
            other.retire(),
            Some(Retirement::Read(Submission {
                queue: 1,
                number: 9
            }))
        );
        assert_eq!(
            first.retire(),
            Some(Retirement::Read(Submission {
                queue: 0,
                number: 8
            }))
        );
        assert_eq!(other.retire(), None);
        first.submitted(0, 10);
        assert_eq!(first.retire(), None);
    }

    #[test]
    fn repeated_submission_invalidates_only_the_live_recording() {
        let mut reused = Phase::Closed;
        let mut unrelated = Phase::Closed;
        reused.submitted(0, 11);
        unrelated.submitted(1, 12);
        reused.submitted(0, 13);
        assert_eq!(
            reused.retire(),
            Some(Retirement::Repeated(Submission {
                queue: 0,
                number: 11
            }))
        );
        assert_eq!(
            unrelated.retire(),
            Some(Retirement::Read(Submission {
                queue: 1,
                number: 12
            }))
        );
        assert_eq!(reused.retire(), None);
        let mut unclosed = Phase::Recording;
        unclosed.submitted(0, 14);
        assert_eq!(unclosed.retire(), None);
    }

    #[test]
    fn abandonment_distinguishes_unsubmitted_and_submitted_recordings() {
        let mut window = Phase::Recording;
        assert_eq!(window.abandonment(), Some(("recording", None)));
        window = Phase::Closed;
        assert_eq!(window.abandonment(), Some(("closed-never-submitted", None)));
        let first = Submission {
            queue: 1,
            number: 42,
        };
        window.submitted(first.queue, first.number);
        assert_eq!(
            window.abandonment(),
            Some(("submitted-unretired", Some(first)))
        );
        window.submitted(0, 43);
        assert_eq!(window.abandonment(), Some(("repeated", Some(first))));
        assert_eq!(window.retire(), Some(Retirement::Repeated(first)));
        assert_eq!(window.abandonment(), None);
    }

    #[test]
    fn empty_snapshot_differs_from_a_program_mismatch() {
        assert_eq!(
            check_snapshot_program(1, std::iter::empty()),
            Err("empty snapshot")
        );
        assert_eq!(
            check_snapshot_program(1, [0x1000_0020, 0x2000_0020].into_iter()),
            Err("snapshot program mismatch")
        );
        assert_eq!(check_snapshot_program(1, [0x1000_0020].into_iter()), Ok(()));
    }
}
