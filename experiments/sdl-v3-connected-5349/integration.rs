//! Integration scenarios driven through the unchanged production SDL tick and snapshot reader.

use super::*;
use crate::{MS, SDL, SimulatedSdl};

extern "C" fn version() -> c_int { 3_004_000 }
extern "C" fn set_main_ready() {}
extern "C" fn set_hint(_: *const c_char, _: *const c_char) -> bool { true }
extern "C" fn init(_: u32) -> bool { true }
extern "C" fn quit() {}
extern "C" fn error() -> *const c_char { c"programmed SDL failure".as_ptr() }
extern "C" fn set_events(_: bool) {}
extern "C" fn set_event_enabled(kind: u32, enabled: bool) {
    SDL.with_borrow_mut(|s| {
        if enabled { s.event_types.insert(kind); } else { s.event_types.remove(&kind); }
    });
}

extern "C" fn has_events(first: u32, last: u32) -> bool {
    SDL.with_borrow(|s| s.events.iter().any(|kind| (first..=last).contains(kind)))
}

extern "C" fn flush_events(first: u32, last: u32) {
    SDL.with_borrow_mut(|s| s.events.retain(|kind| !(first..=last).contains(kind)));
}

extern "C" fn update() { SDL.with_borrow_mut(|s| s.updates.push(MS.get())); }

extern "C" fn gamepads(count: *mut c_int) -> *mut u32 {
    SDL.with_borrow_mut(|s| {
        assert_eq!(s.updates.last(), Some(&MS.get()));
        if s.scan_failures_left > 0 {
            s.scan_failures_left -= 1;
            s.enumerations.push((MS.get(), false));
            return std::ptr::null_mut();
        }
        s.enumerations.push((MS.get(), true));
        let mut ids = s.order.clone();
        // SAFETY: The production wrapper passes a writable integer.
        unsafe { *count = ids.len().try_into().unwrap() };
        ids.push(0);
        let mut list = ids.into_boxed_slice();
        let ptr = list.as_mut_ptr();
        assert!(s.lists.insert(ptr as usize, list).is_none());
        ptr
    })
}

extern "C" fn free(list: *mut c_void) {
    SDL.with_borrow_mut(|s| assert!(s.lists.remove(&(list as usize)).is_some()));
}

fn id(pad: Gamepad) -> u32 { u32::try_from(pad as usize).unwrap() }

extern "C" fn open(pad: u32) -> Gamepad {
    SDL.with_borrow_mut(|s| {
        if !s.devices[&pad].connected {
            return std::ptr::null_mut();
        }
        assert!(s.handles.insert(pad));
        s.opens.push((MS.get(), pad));
        // This fixture uses positive integer IDs as opaque handles. No code dereferences them.
        pad as usize as Gamepad
    })
}

extern "C" fn close(pad: Gamepad) {
    SDL.with_borrow_mut(|s| {
        assert!(s.handles.remove(&id(pad)));
        s.closes.push((MS.get(), id(pad)));
    });
}

extern "C" fn connected(pad: Gamepad) -> bool {
    SDL.with_borrow(|s| s.handles.contains(&id(pad)) && s.devices[&id(pad)].connected)
}

extern "C" fn gamepad_name(_: Gamepad) -> *const c_char { c"synthetic controller".as_ptr() }

extern "C" fn button(pad: Gamepad, which: c_int) -> bool {
    SDL.with_borrow(|s| {
        assert!(s.handles.contains(&id(pad)));
        let d = &s.devices[&id(pad)];
        d.connected && ((d.buttons >> which) & 1 != 0)
    })
}

extern "C" fn axis(pad: Gamepad, which: c_int) -> i16 {
    SDL.with_borrow(|s| {
        assert!(s.handles.contains(&id(pad)));
        let d = &s.devices[&id(pad)];
        if d.connected { d.axes[which as usize] } else { 0 }
    })
}

extern "C" fn rumble(pad: Gamepad, low: u16, high: u16, ms: u32) -> bool {
    SDL.with_borrow_mut(|s| {
        assert!(s.handles.contains(&id(pad)));
        s.motor.push((MS.get(), id(pad), low, high, ms));
        s.devices[&id(pad)].connected
    })
}

fn symbol(name: &CStr) -> Result<Export, String> {
    let ptr = match name.to_bytes() {
        b"SDL_GetVersion" => version as *const (),
        b"SDL_SetMainReady" => set_main_ready as *const (),
        b"SDL_SetHint" => set_hint as *const (),
        b"SDL_Init" => init as *const (),
        b"SDL_Quit" => quit as *const (),
        b"SDL_GetError" => error as *const (),
        b"SDL_free" => free as *const (),
        b"SDL_SetJoystickEventsEnabled" | b"SDL_SetGamepadEventsEnabled" => set_events as *const (),
        b"SDL_SetEventEnabled" => set_event_enabled as *const (),
        b"SDL_HasEvents" => has_events as *const (),
        b"SDL_FlushEvents" => flush_events as *const (),
        b"SDL_UpdateGamepads" => update as *const (),
        b"SDL_GetGamepads" => gamepads as *const (),
        b"SDL_OpenGamepad" => open as *const (),
        b"SDL_CloseGamepad" => close as *const (),
        b"SDL_GamepadConnected" => connected as *const (),
        b"SDL_GetGamepadName" => gamepad_name as *const (),
        b"SDL_GetGamepadButton" => button as *const (),
        b"SDL_GetGamepadAxis" => axis as *const (),
        b"SDL_RumbleGamepad" => rumble as *const (),
        _ => return Err(format!("unknown synthetic SDL export {name:?}")),
    };
    // SAFETY: The symbol is an actual synthetic function with the SDL signature implied by its name.
    Ok(unsafe { std::mem::transmute::<*const (), Export>(ptr) })
}

pub(super) struct Session<'a> {
    pub(super) thread: Thread<'a>,
    pub(super) source: Sdl,
}

impl<'a> Session<'a> {
    pub(super) fn new(shared: &'a Arc<Shared>, api: Api) -> Self {
        Self {
            source: Sdl { shared: shared.clone(), packets: Packets::default() },
            thread: Thread {
                api,
                shared,
                pads: [const { None }; PADS],
                changes: [0; PADS],
                refused: Vec::new(),
                #[cfg(after)]
                last_plug_scan: None,
                rumble_refused: false,
            },
        }
    }

    pub(super) fn tick(&mut self, ms: u64) {
        assert!(MS.get() <= ms);
        MS.set(ms);
        self.thread.tick();
        SDL.with_borrow(|s| assert!(s.lists.is_empty()));
    }

    pub(super) fn slots(&self) -> [Option<u32>; PADS] {
        std::array::from_fn(|slot| self.thread.pads[slot].as_ref().map(|pad| pad.id))
    }

    fn snapshot(&self, slot: usize) -> Snapshot {
        lock(&self.source.shared.pads)[slot].unwrap()
    }
}

fn in_session(scenario: impl FnOnce(&mut Session<'_>)) {
    MS.set(0);
    SDL.set(SimulatedSdl::default());
    let shared = Arc::new(Shared { pads: Mutex::new([None; PADS]), rumble: Mutex::new([None; PADS]) });
    #[cfg(after)]
    configure_device_events(|kind, enabled| set_event_enabled(kind, enabled));
    let mut run = Session::new(&shared, Api::bind(symbol).unwrap());
    scenario(&mut run);
    run.thread.stop();
    SDL.with_borrow(|s| {
        assert!(s.handles.is_empty());
        assert!(s.lists.is_empty());
        assert_eq!(s.pumps, s.updates);
        assert_eq!(s.opens.len(), s.closes.len());
    });
}

#[test]
fn open_pad_hold_axis_and_one_tick_press_are_sampled_between_scans() {
    in_session(|run| {
        SDL.with_borrow_mut(|s| {
            s.attach(1);
            s.button(1, 1, true);
        });
        run.tick(0);
        assert_eq!(run.source.pad(0).unwrap().buttons, B);
        run.tick(1);
        assert_eq!(run.snapshot(0).changes, 1);
        assert_eq!(run.source.pad(0).unwrap().buttons, B);

        SDL.with_borrow_mut(|s| {
            s.button(1, 0, true);
            s.devices.get_mut(&1).unwrap().axes[4] = 16384;
        });
        run.tick(2);
        assert_eq!(run.source.pad(0).unwrap().buttons, A | B);
        assert_eq!(run.snapshot(0).down, 0x0001_3000);
        assert_eq!(run.snapshot(0).changes, 2);
        SDL.with_borrow_mut(|s| {
            s.button(1, 0, false);
            s.devices.get_mut(&1).unwrap().axes[4] = 0;
        });
        run.tick(3);
        assert_eq!(run.source.pad(0).unwrap().buttons, B);
        assert_eq!(run.snapshot(0).changes, 3);
        run.tick(4);
        assert_eq!(run.snapshot(0).changes, 3);
        assert_eq!(run.source.pad(0).unwrap().buttons, B);

        SDL.with_borrow(|s| {
            assert_eq!(s.packet_reads, [(0, 0), (0, 1), (0, 1)]);
            assert_eq!(s.updates, [0, 1, 2, 3, 4]);
            assert_eq!(s.enumerations.len(), if cfg!(after) { 1 } else { 5 });
        });
    });
}

#[test]
fn detach_held_pad_and_reconnect_only_reuses_the_vacant_slot() {
    in_session(|run| {
        SDL.with_borrow_mut(|s| {
            s.attach(10);
            s.attach(20);
            s.button(10, 0, true);
            s.button(20, 1, true);
        });
        run.tick(0);
        assert_eq!(run.slots(), [Some(10), Some(20), None, None]);
        assert_eq!(run.source.pad(0).unwrap().buttons, A);
        SDL.with_borrow_mut(|s| s.detach(10));
        run.tick(1);
        assert!(run.source.pad(0).is_none());
        assert_eq!(run.source.pad(1).unwrap().buttons, B);
        assert_eq!(run.slots(), [None, Some(20), None, None]);
        SDL.with_borrow_mut(|s| s.attach(30));
        let mut reconnect = None;
        for ms in 2..10 {
            run.tick(ms);
            assert_eq!(run.source.pad(1).unwrap().buttons, B);
            if let Some(state) = run.source.pad(0) {
                reconnect.get_or_insert(ms);
                assert_eq!(state.buttons, 0);
            }
        }
        assert_eq!(reconnect, Some(2));
        assert_eq!(run.slots(), [Some(30), Some(20), None, None]);
        assert_eq!(SDL.with_borrow(|s| s.closes.clone()), [(1, 10)]);
        println!("held unplug removed at 1 ms; replacement first observed at {} ms", reconnect.unwrap());
    });
}

#[test]
fn fifth_controller_gets_the_first_free_slot_without_repacking() {
    in_session(|run| {
        SDL.with_borrow_mut(|s| (1..=5).for_each(|id| s.attach(id)));
        run.tick(0);
        assert_eq!(run.slots(), [Some(1), Some(2), Some(3), Some(4)]);
        SDL.with_borrow_mut(|s| s.detach(2));
        run.tick(1);
        assert_eq!(run.slots(), [Some(1), Some(5), Some(3), Some(4)]);
        assert_eq!(SDL.with_borrow(|s| s.opens.clone()), [(0,1), (0,2), (0,3), (0,4), (1,5)]);
    });
}

#[test]
fn rumble_is_delivered_resends_stops_and_does_not_leak_to_the_next_pad() {
    in_session(|run| {
        SDL.with_borrow_mut(|s| s.attach(1));
        run.tick(0);
        let mut motor = run.source.rumbler();
        motor(0, 111, 222);
        run.tick(1);
        run.tick(1000);
        run.tick(1001);
        motor(0, 0, 0);
        run.tick(1002);
        run.tick(3000);
        SDL.with_borrow_mut(|s| s.detach(1));
        run.tick(3001);
        motor(0, 333, 444);
        run.tick(3002);
        SDL.with_borrow_mut(|s| s.attach(2));
        run.tick(3010);
        assert_eq!(run.slots()[0], Some(2));
        assert_eq!(SDL.with_borrow(|s| s.motor.clone()), [
            (1, 1, 111, 222, 2000), (1001, 1, 111, 222, 2000), (1002, 1, 0, 0, 0),
        ]);
    });
}

#[test]
fn failed_scan_keeps_sampling_and_limits_retry_for_new_devices() {
    in_session(|run| {
        SDL.with_borrow_mut(|s| s.attach(1));
        run.tick(0);
        SDL.with_borrow_mut(|s| {
            s.attach(2);
            s.button(1, 0, true);
            s.scan_failures_left = 1;
        });
        run.tick(8);
        assert_eq!(run.slots(), [Some(1), None, None, None]);
        assert_eq!(run.source.pad(0).unwrap().buttons, A);
        let mut first = None;
        for ms in 9..=16 {
            run.tick(ms);
            if run.source.pad(1).is_some() {
                first.get_or_insert(ms);
            }
        }
        assert_eq!(first, Some(9));
        println!("failed enumeration at 8 ms; new pad first observed at {} ms", first.unwrap());
        SDL.with_borrow_mut(|s| {
            s.detach(1);
            s.scan_failures_left = 1;
        });
        run.tick(17);
        assert_eq!(run.slots()[0], Some(1));
        run.tick(18);
        assert!(run.source.pad(0).is_none());
        assert_eq!(run.slots()[1], Some(2));
        assert_eq!(SDL.with_borrow(|s| s.enumerations.last().copied()), Some((18, true)));
    });
}

#[test]
fn pulse_completed_during_discovery_is_observable_only_when_enumeration_opens_the_pad() {
    in_session(|run| {
        run.tick(0);
        let mut captured = Vec::new();
        let mut first = None;
        for ms in 1..=8 {
            SDL.with_borrow_mut(|s| match ms {
                1 => s.attach(1),
                2 => s.button(1, 0, true),
                7 => s.button(1, 0, false),
                _ => {},
            });
            run.tick(ms);
            if let Some(pad) = run.source.pad(0) {
                first.get_or_insert(ms);
                if pad.buttons & A != 0 {
                    captured.push(ms);
                }
            }
        }
        assert_eq!(first, Some(1));
        assert_eq!(captured, vec![2,3,4,5,6]);
        println!("first open at {} ms; 5 ms attach-time pulse observed at {:?}", first.unwrap(), captured);
    });
}

#[test]
fn immediate_scan_failure_retries_even_after_the_only_notice_was_drained() {
    in_session(|run| {
        run.tick(0);
        SDL.with_borrow_mut(|s| {
            s.attach(71);
            s.events.retain(|kind| *kind == 0x653);
            s.scan_failures_left = 1;
        });
        run.tick(1);
        assert!(run.source.pad(0).is_none());
        SDL.with_borrow(|s| assert!(s.events.is_empty()));
        SDL.with_borrow_mut(|s| s.button(71, 0, true));
        run.tick(2);
        assert_eq!(run.source.pad(0).unwrap().buttons, A);
        SDL.with_borrow(|s| assert_eq!(s.enumerations, [(0, true), (1, false), (2, true)]));
        println!("single added event, failed at tick 1, held A visible at tick 2");
    });
}

#[test]
fn missing_device_notifications_still_leave_the_periodic_fallback() {
    in_session(|run| {
        run.tick(0);
        SDL.with_borrow_mut(|s| {
            s.attach(12);
            s.events.clear();
            s.button(12, 0, true);
        });
        let mut first = None;
        for tick in 1..=8 {
            run.tick(tick);
            if let Some(state) = run.source.pad(0) {
                assert_eq!(state.buttons, A);
                first.get_or_insert(tick);
            }
        }
        assert_eq!(first, Some(if cfg!(after) { 8 } else { 1 }));
        println!("both add notifications suppressed, first observation at tick {}", first.unwrap());
    });
}
