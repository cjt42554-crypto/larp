//! Bounded motor samples for comparing the native HID and SDL paths.

use std::sync::Mutex;

const TARGET: &str = "larp_hle::rumble_probe";
const LIMIT: usize = 16;

#[derive(Clone, Copy)]
#[repr(usize)]
enum Channel {
    Queue,
    NativeUsb,
    NativeBluetooth,
    Sdl,
}

impl Channel {
    const ALL: [Self; 4] = [
        Self::Queue,
        Self::NativeUsb,
        Self::NativeBluetooth,
        Self::Sdl,
    ];

    fn label(self) -> &'static str {
        match self {
            Self::Queue => "queue",
            Self::NativeUsb => "native_usb",
            Self::NativeBluetooth => "native_bluetooth",
            Self::Sdl => "sdl",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Wire {
    flag0_vibration: u8,
    flag2_vibration: Option<u8>,
    motor_left: u8,
    motor_right: u8,
}

impl Wire {
    fn read(bluetooth: bool, report: &[u8]) -> Option<Self> {
        let common = if bluetooth { 3 } else { 1 };
        Some(Self {
            // Ignore the trigger and light bar bits in these bytes.
            flag0_vibration: report.get(common)? & 0x03,
            flag2_vibration: report.get(common + 38).map(|byte| byte & 0x04),
            motor_left: *report.get(common + 3)?,
            motor_right: *report.get(common + 2)?,
        })
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Sample {
    low: u16,
    high: u16,
    wire: Option<Wire>,
}

struct Series {
    samples: [Option<Sample>; LIMIT],
    len: usize,
    printed: usize,
}

impl Series {
    const fn new() -> Self {
        Self {
            samples: [None; LIMIT],
            len: 0,
            printed: 0,
        }
    }

    fn push(&mut self, sample: Sample) {
        if self.len == LIMIT {
            return;
        }
        if let Some(previous) = self.len.checked_sub(1) {
            if self.samples[previous] == Some(sample) {
                return;
            }
        } else if (sample.low, sample.high) == (0, 0) {
            return;
        }
        self.samples[self.len] = Some(sample);
        self.len += 1;
    }

    fn take_new(&mut self) -> [Option<Sample>; LIMIT] {
        let mut pending = [None; LIMIT];
        let new = &self.samples[self.printed..self.len];
        pending[..new.len()].copy_from_slice(new);
        self.printed = self.len;
        pending
    }
}

static SAMPLES: [Mutex<Series>; Channel::ALL.len()] =
    [const { Mutex::new(Series::new()) }; Channel::ALL.len()];

fn enabled() -> bool {
    tracing::enabled!(target: TARGET, tracing::Level::TRACE)
}

fn capture(channel: Channel, sample: Sample) {
    // The title's input-update thread and the backend readers never wait
    // for diagnostics, including while the rumble thread drains samples.
    if let Ok(mut series) = SAMPLES[channel as usize].try_lock() {
        series.push(sample);
    }
}

pub(super) fn queued(low: u16, high: u16) {
    if enabled() {
        capture(
            Channel::Queue,
            Sample {
                low,
                high,
                wire: None,
            },
        );
    }
}

pub(super) fn sdl(low: u16, high: u16) {
    if enabled() {
        capture(
            Channel::Sdl,
            Sample {
                low,
                high,
                wire: None,
            },
        );
    }
}

pub(super) fn native(bluetooth: bool, low: u16, high: u16, report: &[u8]) {
    if enabled()
        && let Some(wire) = Wire::read(bluetooth, report)
    {
        let channel = if bluetooth {
            Channel::NativeBluetooth
        } else {
            Channel::NativeUsb
        };
        capture(
            channel,
            Sample {
                low,
                high,
                wire: Some(wire),
            },
        );
    }
}

/// Write records on the hub's rumble thread, after releasing every sample lock.
pub(super) fn flush() {
    if !enabled() {
        return;
    }
    for channel in Channel::ALL {
        let pending = match SAMPLES[channel as usize].try_lock() {
            Ok(mut series) => series.take_new(),
            Err(_) => continue,
        };
        for sample in pending.into_iter().flatten() {
            let channel = channel.label();
            let Sample { low, high, wire } = sample;
            if let Some(wire) = wire {
                tracing::trace!(
                    target: TARGET,
                    channel,
                    low,
                    high,
                    flag0_vibration = wire.flag0_vibration,
                    flag2_vibration = wire.flag2_vibration,
                    motor_left = wire.motor_left,
                    motor_right = wire.motor_right,
                    "rumble sample"
                );
            } else {
                tracing::trace!(target: TARGET, channel, low, high, "rumble sample");
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn levels(low: u16, high: u16) -> Sample {
        Sample {
            low,
            high,
            wire: None,
        }
    }

    #[test]
    fn repeated_values_are_folded_and_a_return_to_zero_is_kept() {
        let mut series = Series::new();
        let off = levels(0, 0);
        let on = levels(0x3400, 0x1200);
        series.push(off);
        series.push(on);
        series.push(on);
        series.push(off);
        series.push(off);
        let first: Vec<_> = series.take_new().into_iter().flatten().collect();
        assert_eq!(first, [on, off]);
        assert!(series.take_new().into_iter().all(|event| event.is_none()));
        series.push(off);
        series.push(on);
        let second: Vec<_> = series.take_new().into_iter().flatten().collect();
        assert_eq!(second, [on]);
    }

    #[test]
    fn draining_keeps_the_process_lifetime_limit() {
        let mut series = Series::new();
        for low in 1..=4 {
            series.push(levels(low, 1));
        }
        assert_eq!(series.take_new().into_iter().flatten().count(), 4);
        for low in 5..=40 {
            series.push(levels(low, 1));
        }
        let pending: Vec<_> = series.take_new().into_iter().flatten().collect();
        assert_eq!(pending.len(), LIMIT - 4);
        assert_eq!(pending.last(), Some(&levels(LIMIT as u16, 1)));
        series.push(levels(400, 0));
        assert!(series.take_new().into_iter().all(|event| event.is_none()));
    }

    #[test]
    fn native_reports_capture_only_the_motor_fields() {
        for (bluetooth, common) in [(false, 1), (true, 3)] {
            let mut r = [0xff; 48];
            r[common + 2] = 0x12;
            r[common + 3] = 0x34;
            assert_eq!(
                Wire::read(bluetooth, &r),
                Some(Wire {
                    flag0_vibration: 0x03,
                    flag2_vibration: Some(0x04),
                    motor_left: 0x34,
                    motor_right: 0x12,
                })
            );
            assert_eq!(
                Wire::read(bluetooth, &r[..32]).unwrap().flag2_vibration,
                None
            );
            assert_eq!(Wire::read(bluetooth, &r[..common + 3]), None);
        }
    }
}
