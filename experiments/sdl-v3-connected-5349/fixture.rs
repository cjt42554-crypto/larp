//! Deliberately process-local input backend and deterministic clock for both SDL source revisions.

#![allow(dead_code, unused_variables)]

use std::cell::{Cell, RefCell};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Mutex, MutexGuard, PoisonError};
use std::time::Duration;

#[macro_export]
macro_rules! quiet { ($($token:tt)*) => {} }

mod tracing { pub(crate) use crate::quiet as debug; pub(crate) use crate::quiet as info; pub(crate) use crate::quiet as warn; }
mod larp_tracy { pub fn thread_name(_: &str) {} }
mod mouse {
    pub enum ControlsMode { Auto, Mnk, Pad }
}

include!("generated/common.rs");

mod host {
    use super::*;
    const XINPUT_GAMEPAD_DPAD_UP: u16 = 0x0001;
    const XINPUT_GAMEPAD_DPAD_DOWN: u16 = 0x0002;
    const XINPUT_GAMEPAD_DPAD_LEFT: u16 = 0x0004;
    const XINPUT_GAMEPAD_DPAD_RIGHT: u16 = 0x0008;
    const XINPUT_GAMEPAD_START: u16 = 0x0010;
    const XINPUT_GAMEPAD_BACK: u16 = 0x0020;
    const XINPUT_GAMEPAD_LEFT_THUMB: u16 = 0x0040;
    const XINPUT_GAMEPAD_RIGHT_THUMB: u16 = 0x0080;
    const XINPUT_GAMEPAD_LEFT_SHOULDER: u16 = 0x0100;
    const XINPUT_GAMEPAD_RIGHT_SHOULDER: u16 = 0x0200;
    const XINPUT_GAMEPAD_A: u16 = 0x1000;
    const XINPUT_GAMEPAD_B: u16 = 0x2000;
    const XINPUT_GAMEPAD_X: u16 = 0x4000;
    const XINPUT_GAMEPAD_Y: u16 = 0x8000;
    include!("generated/xinput.rs");
    pub(super) fn keys() -> Vec<KeyState> { panic!("physical keyboard access is excluded") }
}

#[cfg(after)]
#[path = "generated/head/sdl.rs"]
mod sdl;
#[cfg(not(after))]
#[path = "generated/base/sdl.rs"]
mod sdl;

thread_local! {
    static MS: Cell<u64> = const { Cell::new(0) };
    static SDL: RefCell<SimulatedSdl> = RefCell::new(SimulatedSdl::default());
}

#[derive(Clone, Copy)]
struct FixtureInstant(u64);

impl FixtureInstant {
    fn now() -> Self { Self(MS.get()) }
    fn elapsed(&self) -> Duration { Self::now().saturating_duration_since(*self) }
    fn saturating_duration_since(self, old: Self) -> Duration { Duration::from_millis(self.0.saturating_sub(old.0)) }
}

impl std::ops::Add<Duration> for FixtureInstant {
    type Output = Self;
    fn add(self, duration: Duration) -> Self { Self(self.0 + u64::try_from(duration.as_millis()).unwrap()) }
}

fn now() -> u64 { 1000 * MS.get() }

fn record_pump() {
    SDL.with_borrow_mut(|s| s.pumps.push(MS.get()));
}

#[cfg(real_sdl)]
fn real_sdl_symbol(name: &std::ffi::CStr) -> Result<unsafe extern "system" fn() -> isize, String> {
    unsafe extern "C" {
        fn fixture_symbol(name: *const std::ffi::c_char) -> *const std::ffi::c_void;
    }
    // SAFETY: dlsym resolves the loaded SDL library's export of this C string.
    let address = unsafe { fixture_symbol(name.as_ptr()) };
    if address.is_null() {
        return Err(format!("no real SDL export {name:?}"));
    }
    // SAFETY: Api::bind restores the matching SDL declaration of the named export.
    Ok(unsafe { std::mem::transmute::<*const std::ffi::c_void, unsafe extern "system" fn() -> isize>(address) })
}

mod stats {
    pub(super) fn host_packet(slot: usize, steps: u32) {
        super::SDL.with_borrow_mut(|s| s.packet_reads.push((slot, steps)));
    }
}

#[derive(Clone, Default)]
struct Device {
    buttons: u32,
    axes: [i16; 6],
    connected: bool,
}

#[derive(Default)]
struct SimulatedSdl {
    devices: BTreeMap<u32, Device>,
    order: Vec<u32>,
    handles: BTreeSet<u32>,
    lists: BTreeMap<usize, Box<[u32]>>,
    scan_failures_left: usize,
    event_types: BTreeSet<u32>,
    events: Vec<u32>,
    enumerations: Vec<(u64, bool)>,
    updates: Vec<u64>,
    pumps: Vec<u64>,
    opens: Vec<(u64,u32)>,
    closes: Vec<(u64,u32)>,
    motor: Vec<(u64,u32,u16,u16,u32)>,
    packet_reads: Vec<(usize,u32)>,
}

impl SimulatedSdl {
    fn queue(&mut self, kind: u32) {
        if self.event_types.contains(&kind) {
            self.events.push(kind);
        }
    }

    fn attach(&mut self, id: u32) {
        self.queue(0x605);
        self.queue(0x653);
        assert!(self.devices.insert(id, Device { connected: true, ..Device::default() }).is_none());
        self.order.push(id);
    }

    fn detach(&mut self, id: u32) {
        self.queue(0x606);
        self.queue(0x654);
        self.devices.get_mut(&id).unwrap().connected = false;
        self.order.retain(|&other| id != other);
    }

    fn button(&mut self, id: u32, button: usize, down: bool) {
        let device = self.devices.get_mut(&id).unwrap();
        let bit = 1 << button;
        device.buttons = (device.buttons & !bit) | if down { bit } else { 0 };
    }
}
