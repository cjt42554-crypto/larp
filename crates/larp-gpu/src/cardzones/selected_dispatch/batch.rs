//! Timestamp pairs and accounting for one selected host call per pair.

use std::{fmt, num::NonZeroU64};

pub(super) const PAIRS: u32 = 128;
pub(super) const QUERIES: u32 = 2 * PAIRS;
const REPORT_ROWS: usize = 16_384;

/// Emit both reserved endpoints around one command.
pub(super) fn bracket(first: u32, mut stamp: impl FnMut(u32), dispatch: impl FnOnce()) {
    stamp(first);
    dispatch();
    stamp(first + 1);
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(super) enum Queue {
    Graphics,
    Compute,
}

impl Queue {
    pub(super) fn name(self) -> &'static str {
        match self {
            Self::Graphics => "graphics",
            Self::Compute => "compute",
        }
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub(super) struct Recorded {
    pub(super) pairs: u32,
    allocation_lost: u64,
    capacity_lost: u64,
}

impl Recorded {
    fn calls(self) -> u64 {
        u64::from(self.pairs) + self.allocation_lost + self.capacity_lost
    }
}

#[derive(PartialEq, Eq, Default)]
enum Phase {
    #[default]
    Open,
    Closed,
    Landed,
}

#[derive(Default)]
pub(super) struct Batch {
    pub(super) groups: Vec<[u32; 3]>,
    recorded: Recorded,
    phase: Phase,
}

impl Batch {
    pub(super) fn open(&self) -> bool {
        self.phase == Phase::Open
    }

    pub(super) fn reserve(&mut self, groups: [u32; 3], allocated: bool) -> Option<u32> {
        if !self.open() {
            return None;
        }
        if !allocated {
            self.recorded.allocation_lost += 1;
            return None;
        }
        let pair = self.recorded.pairs;
        if pair == PAIRS {
            self.recorded.capacity_lost += 1;
            return None;
        }
        if self.groups.capacity() < PAIRS as usize {
            self.groups.reserve_exact(PAIRS as usize);
        }
        self.groups.push(groups);
        self.recorded.pairs += 1;
        Some(pair * 2)
    }

    pub(super) fn seal(&mut self) -> Option<Recorded> {
        if !self.open() || self.recorded == Recorded::default() {
            return None;
        }
        self.phase = Phase::Closed;
        Some(self.recorded)
    }

    pub(super) fn can_land(&self) -> bool {
        self.phase == Phase::Closed
    }

    pub(super) fn land(&mut self) -> Option<Recorded> {
        if !self.can_land() {
            return None;
        }
        self.phase = Phase::Landed;
        Some(self.recorded)
    }

    pub(super) fn reset(&mut self) -> Option<(Recorded, bool)> {
        let recorded = std::mem::take(&mut self.recorded);
        let phase = std::mem::take(&mut self.phase);
        self.groups.clear();
        (phase != Phase::Landed && recorded != Recorded::default())
            .then_some((recorded, phase == Phase::Closed))
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub(super) struct Totals {
    pub(super) observed: u64,
    pub(super) allocation_lost: u64,
    pub(super) capacity_lost: u64,
    pub(super) pending: u64,
    pub(super) abandoned: u64,
    pub(super) clock_lost: u64,
    pub(super) invalid: u64,
    pub(super) export_lost: u64,
    pub(super) exported: u64,
    pub(super) repeats: u64,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(super) struct Row {
    pub(super) queue: Queue,
    pub(super) groups: [u32; 3],
    pub(super) hz: NonZeroU64,
    pub(super) begin: u64,
    pub(super) end: u64,
}

#[derive(Default)]
pub(super) struct Ledger {
    pub(super) totals: Totals,
    pub(super) rows: Vec<Row>,
    pub(super) windows: u64,
}

/// Numeric report shared by the runtime and the offline format witness.
pub(super) struct WindowText<'a> {
    pub(super) program: &'a str,
    pub(super) window: u64,
    pub(super) totals: Totals,
    pub(super) rows: &'a [Row],
}

impl fmt::Display for WindowText<'_> {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let Totals {
            observed,
            allocation_lost,
            capacity_lost,
            pending,
            abandoned,
            clock_lost,
            invalid,
            export_lost,
            exported,
            repeats,
        } = self.totals;
        write!(
            f,
            "selected dispatch timing: v1 program={} window={} observed={observed} allocation_lost={allocation_lost} \
             capacity_lost={capacity_lost} pending={pending} abandoned={abandoned} clock_lost={clock_lost} \
             invalid={invalid} export_lost={export_lost} exported={exported} repeats={repeats} rows=",
            self.program, self.window
        )?;
        if self.rows.is_empty() {
            return f.write_str("-");
        }
        for (i, row) in self.rows.iter().enumerate() {
            if i > 0 {
                f.write_str(";")?;
            }
            let [x, y, z] = row.groups;
            write!(
                f,
                "{},{x},{y},{z},{},{},{}",
                row.queue.name(),
                row.hz,
                row.begin,
                row.end
            )?;
        }
        Ok(())
    }
}

impl Ledger {
    fn record(&mut self, recording: Recorded) {
        self.totals.observed += recording.calls();
        self.totals.allocation_lost += recording.allocation_lost;
        self.totals.capacity_lost += recording.capacity_lost;
    }

    pub(super) fn close(&mut self, recording: Recorded) {
        self.record(recording);
        self.totals.pending += u64::from(recording.pairs);
    }

    pub(super) fn abandon(&mut self, recording: Recorded, was_closed: bool) {
        let count = u64::from(recording.pairs);
        if was_closed {
            self.totals.pending -= count;
        } else {
            self.record(recording);
        }
        self.totals.abandoned += count;
    }

    /// The shared buffer can hold any replay's timestamps. Keep none of them.
    pub(super) fn discard_repeated(&mut self, recording: Recorded, extra_executions: usize) {
        self.totals.repeats += recording.calls().saturating_mul(extra_executions as u64);
        self.abandon(recording, true);
    }

    pub(super) fn land(
        &mut self,
        queue: Queue,
        groups: &[[u32; 3]],
        ticks: &[u64],
        hz: Option<NonZeroU64>,
    ) {
        self.totals.pending -= groups.len() as u64;
        let Some(hz) = hz else {
            self.totals.clock_lost += groups.len() as u64;
            return;
        };
        if ticks.len() != 2 * groups.len() {
            self.totals.invalid += groups.len() as u64;
            return;
        }
        for (&groups, pair) in groups.iter().zip(ticks.chunks_exact(2)) {
            let (begin, end) = (pair[0], pair[1]);
            if end < begin {
                self.totals.invalid += 1;
            } else if self.rows.len() == REPORT_ROWS {
                self.totals.export_lost += 1;
            } else {
                self.rows.push(Row {
                    queue,
                    groups,
                    hz,
                    begin,
                    end,
                });
                self.totals.exported += 1;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn accounted(s: Totals) -> u64 {
        s.allocation_lost
            + s.capacity_lost
            + s.pending
            + s.abandoned
            + s.clock_lost
            + s.invalid
            + s.export_lost
            + s.exported
    }

    #[test]
    fn one_complete_pair_per_call_and_no_half_pair_when_full() {
        let mut batch = Batch::default();
        let mut ledger = Ledger::default();
        for i in 0..PAIRS {
            assert_eq!(batch.reserve([i + 1, 2, 3], true), Some(i * 2));
        }
        assert_eq!(batch.reserve([30, 40, 50], true), None);
        ledger.close(batch.seal().expect("input has timestamps"));
        assert!(batch.seal().is_none());
        assert_eq!(ledger.totals.pending, u64::from(PAIRS));
        assert!(batch.land().is_some());
        let ticks: Vec<u64> = (0..u64::from(PAIRS))
            .flat_map(|i| [i * 13 + 1, i * 13 + 10])
            .collect();
        ledger.land(Queue::Compute, &batch.groups, &ticks, NonZeroU64::new(1000));
        assert_eq!(ledger.rows.len(), PAIRS as usize);
        assert_eq!(
            ledger.rows[9],
            Row {
                queue: Queue::Compute,
                groups: [10, 2, 3],
                hz: NonZeroU64::new(1000).unwrap(),
                begin: 118,
                end: 127,
            }
        );
        assert!(batch.land().is_none());
        assert!(batch.reset().is_none());
        assert_eq!(batch.reserve([17, 2, 3], true), Some(0));
        assert_eq!(ledger.totals.capacity_lost, 1);
        assert_eq!(ledger.totals.pending, 0);
        assert_eq!(accounted(ledger.totals), ledger.totals.observed);
    }

    #[test]
    fn unsubmitted_and_never_landed_pairs_stay_distinct_from_invalid_readbacks() {
        let mut ledger = Ledger::default();
        let mut batch = Batch::default();
        assert_eq!(batch.reserve([1, 2, 3], false), None);
        assert_eq!(batch.reserve([1, 2, 3], true), Some(0));
        let (counts, closed) = batch.reset().expect("canceled before close");
        assert!(!closed);
        ledger.abandon(counts, closed);
        assert_eq!(ledger.totals.allocation_lost, 1);
        assert_eq!(ledger.totals.pending, 0);
        assert_eq!(ledger.totals.abandoned, 1);

        batch.reserve([2, 2, 3], true);
        ledger.close(batch.seal().unwrap());
        assert_eq!(ledger.totals.pending, 1);
        let (counts, closed) = batch.reset().expect("canceled after close");
        assert!(closed);
        ledger.abandon(counts, closed);
        assert_eq!(ledger.totals.pending, 0);
        assert_eq!(ledger.totals.abandoned, 2);
        assert!(batch.land().is_none());

        batch.reserve([4, 5, 6], true);
        batch.reserve([6, 5, 4], true);
        ledger.close(batch.seal().unwrap());
        assert!(batch.land().is_some());
        ledger.land(
            Queue::Graphics,
            &batch.groups,
            &[5, 3, 12, 12],
            NonZeroU64::new(1),
        );
        assert_eq!(ledger.totals.invalid, 1);
        assert_eq!(ledger.rows[0].groups, [6, 5, 4]);
        assert_eq!(ledger.rows[0].end, ledger.rows[0].begin);
        assert_eq!(accounted(ledger.totals), ledger.totals.observed);
    }

    #[test]
    fn absent_frequency_and_short_readback_are_counted() {
        let mut ledger = Ledger::default();
        for hz in [None, NonZeroU64::new(900)] {
            ledger.close(Recorded {
                pairs: 1,
                ..Recorded::default()
            });
            ledger.land(Queue::Compute, &[[1, 1, 1]], &[100], hz);
        }
        assert_eq!(ledger.totals.clock_lost, 1);
        assert_eq!(ledger.totals.invalid, 1);
        assert_eq!(accounted(ledger.totals), ledger.totals.observed);
    }

    #[test]
    fn repeated_recording_is_fully_abandoned_before_any_rows_are_exposed() {
        let mut batch = Batch::default();
        let mut ledger = Ledger::default();
        batch.reserve([1, 1, 1], false);
        batch.reserve([2, 1, 1], true);
        batch.reserve([3, 1, 1], true);
        ledger.close(batch.seal().unwrap());
        assert_eq!(ledger.totals.pending, 2);

        let copy = batch
            .land()
            .expect("the first landing claims the closed batch");
        // Three original calls and two more executions of the recording.
        ledger.discard_repeated(copy, 2);
        assert_eq!(ledger.totals.observed, 3);
        assert_eq!(ledger.totals.allocation_lost, 1);
        assert_eq!(ledger.totals.pending, 0);
        assert_eq!(ledger.totals.abandoned, 2);
        assert_eq!(ledger.totals.repeats, 6);
        assert_eq!(ledger.totals.exported, 0);
        assert!(ledger.rows.is_empty());
        assert!(!batch.can_land());
        assert!(batch.land().is_none());
        assert_eq!(accounted(ledger.totals), ledger.totals.observed);

        // Reusing the same host-list recording state can have ordinary
        // timings again after reset without inheriting the replay count.
        assert!(batch.reset().is_none());
        assert_eq!(batch.reserve([9, 1, 1], true), Some(0));
        ledger.close(batch.seal().unwrap());
        assert!(batch.land().is_some());
        ledger.land(
            Queue::Graphics,
            &batch.groups,
            &[10, 12],
            NonZeroU64::new(1_000),
        );
        assert_eq!(ledger.rows.len(), 1);
        assert_eq!(ledger.rows[0].groups, [9, 1, 1]);
        assert_eq!(ledger.totals.repeats, 6);
        assert_eq!(ledger.totals.abandoned, 2);
        assert_eq!(accounted(ledger.totals), ledger.totals.observed);
    }

    #[test]
    fn bracket_takes_distinct_stamps_around_each_real_call() {
        let calls = std::cell::RefCell::new(Vec::new());
        for first in [0, QUERIES - 2] {
            bracket(
                first,
                |index| calls.borrow_mut().push(Some(index)),
                || calls.borrow_mut().push(None),
            );
        }
        assert_eq!(
            calls.into_inner(),
            [Some(0), None, Some(1), Some(254), None, Some(255)]
        );
    }
}
