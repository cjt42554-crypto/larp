//! SDL's own virtual backend through the production GameInput SDL loop.

use super::lifecycle::Session;
use super::*;
use crate::{MS, SDL, SimulatedSdl};

unsafe extern "C" {
    fn fixture_disable_hidapi() -> bool;
    fn fixture_sdl_events_active() -> bool;
    fn fixture_event_enabled(event: u32) -> bool;
    fn fixture_has_event(event: u32) -> bool;
    fn fixture_remap(index: u32) -> bool;
    fn fixture_attach(index: u32) -> u32;
    fn fixture_detach(index: u32) -> bool;
    fn fixture_detach_all();
    fn fixture_button(index: u32, button: u32, down: bool) -> bool;
    fn fixture_motor(index: u32) -> u64;
}

fn run_virtual(scenario: impl FnOnce(&mut Session<'_>)) {
    assert!(!std::path::Path::new("/dev/input").exists());
    assert!(!std::path::Path::new("/run/udev").exists());
    assert!(!std::path::Path::new("/run/dbus").exists());
    assert!(std::env::var_os("DISPLAY").is_none() && std::env::var_os("WAYLAND_DISPLAY").is_none());
    MS.set(0);
    SDL.set(SimulatedSdl::default());
    // SAFETY: The pristine process hasn't initialized the SDL joystick subsystem.
    assert!(unsafe { fixture_disable_hidapi() });
    let (api, version) = sdl().unwrap();
    assert_eq!(api.gamepads(), Some(vec![]));
    // SAFETY: SDL has initialized its gamepad subsystem on this thread.
    let enabled: Vec<_> = (0x600..=0x608).chain(0x650..=0x65b)
        .filter(|&kind| unsafe { fixture_event_enabled(kind) })
        .collect();
    #[cfg(after)]
    assert_eq!(enabled, [0x605, 0x606, 0x653, 0x654, 0x655]);
    #[cfg(not(after))]
    assert!(!unsafe { fixture_sdl_events_active() });
    println!("enabled device/input event types {enabled:x?}");
    let shared = Arc::new(Shared { pads: Mutex::new([None; PADS]), rumble: Mutex::new([None; PADS]) });
    let mut run = Session::new(&shared, api);
    println!("{version}; empty initial gamepad list in isolated device namespace");
    let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| scenario(&mut run)));
    // SAFETY: All attached fixture devices and their controlling joystick handles belong to this process.
    unsafe { fixture_detach_all() };
    run.thread.stop();
    if let Err(panic) = result {
        std::panic::resume_unwind(panic);
    }
}

fn attach(index: u32) -> u32 {
    // SAFETY: These indices select previously empty process-local virtual handles.
    let id = unsafe { fixture_attach(index) };
    assert_ne!(id, 0, "the SDL virtual controller must attach");
    id
}

fn button(index: u32, control: u32, down: bool) {
    // SAFETY: The fixture owns the previously attached virtual controller.
    assert!(unsafe { fixture_button(index, control, down) });
}

fn motor_record(index: u32) -> (u32, u16, u16) {
    // SAFETY: Index is a record slot of the test-owned static virtual controller table.
    let raw = unsafe { fixture_motor(index) };
    ((raw >> 32) as u32, (raw >> 16) as u16, raw as u16)
}

#[test]
fn real_virtual_held_release_rumble_and_reconnect() {
    run_virtual(|run| {
        let first = attach(0);
        let second = attach(1);
        button(1, 1, true);
        run.tick(0);
        assert_eq!(run.slots(), [Some(first), Some(second), None, None]);
        assert_eq!(run.source.pad(1).unwrap().buttons, B);
        let mut motor = run.source.rumbler();

        button(0, 0, true);
        motor(0, 1234, 5678);
        run.tick(1);
        assert_eq!(run.source.pad(0).unwrap().buttons, A);
        assert_eq!(motor_record(0), (1, 1234, 5678));
        button(0, 0, false);
        motor(0, 0, 0);
        run.tick(2);
        assert_eq!(run.source.pad(0).unwrap().buttons, 0);
        assert_eq!(motor_record(0), (2, 0, 0));
        assert_eq!(motor_record(1), (0, 0, 0));
        println!("one-tick south press and release sampled; virtual rumble callbacks 1234/5678 then 0/0");

        button(0, 0, true);
        run.tick(3);
        assert_eq!(run.source.pad(0).unwrap().buttons, A);
        // SAFETY: This removes the fixture's own virtual controller, with its button held.
        assert!(unsafe { fixture_detach(0) });
        run.tick(4);
        assert!(run.source.pad(0).is_none());
        assert_eq!(run.source.pad(1).unwrap().buttons, B);
        let replacement = attach(2);
        assert_ne!(replacement, first);
        let mut seen_at = None;
        for ms in 5..=12 {
            run.tick(ms);
            assert_eq!(run.slots()[1], Some(second));
            assert_eq!(run.source.pad(1).unwrap().buttons, B);
            if let Some(state) = run.source.pad(0) {
                seen_at.get_or_insert(ms);
                assert_eq!(state.buttons, 0);
            }
        }
        assert_eq!(run.slots(), [Some(replacement), Some(second), None, None]);
        assert_eq!(seen_at, Some(5));
        println!("held detach cleared slot 0 at 4 ms; replacement filled it at {} ms; slot 1 stayed held", seen_at.unwrap());
    });
}

#[test]
fn real_virtual_attach_notice_preserves_the_short_pulse() {
    run_virtual(|run| {
        run.tick(0);
        let id = attach(0);
        let mut first = None;
        let mut observed = Vec::new();
        for ms in 1..=8 {
            if ms == 2 {
                button(0, 0, true);
            } else if ms == 7 {
                button(0, 0, false);
            }
            run.tick(ms);
            if let Some(state) = run.source.pad(0) {
                assert_eq!(run.slots()[0], Some(id));
                first.get_or_insert(ms);
                if state.buttons & A != 0 {
                    observed.push(ms);
                }
            }
        }
        assert_eq!(first, Some(1));
        assert_eq!(observed, vec![2, 3, 4, 5, 6]);
        println!("new virtual pad first observed at {} ms; 5 ms pulse seen at {:?}", first.unwrap(), observed);
    });
}

#[test]
fn remapping_the_attached_virtual_device_preserves_its_slot_and_updates_its_buttons() {
    run_virtual(|run| {
        let id = attach(0);
        button(0, 0, true);
        run.tick(0);
        assert_eq!(run.source.pad(0).unwrap().buttons, A);
        assert!(unsafe { fixture_remap(0) });
        let notified = unsafe { fixture_has_event(0x655) };
        if cfg!(after) {
            assert!(notified);
        }
        run.tick(1);
        assert_eq!(run.slots()[0], Some(id));
        assert_eq!(run.source.pad(0).unwrap().buttons, B);
        if cfg!(after) {
            assert!(!unsafe { fixture_has_event(0x655) });
        }
        println!("same slot after mapping change; physical button zero now produces B; remap queued={notified}");
    });
}

#[cfg(cpu_bench)]
mod cpu {
    use super::*;

    unsafe extern "C" {
        fn fixture_reset_counts();
        fn fixture_call_count(index: u32) -> u64;
        fn fixture_count_get_gamepads(count: *mut c_int) -> *mut u32;
        fn fixture_count_update_gamepads();
        fn fixture_count_gamepad_button(pad: Gamepad, button: c_int) -> bool;
        fn fixture_count_gamepad_axis(pad: Gamepad, axis: c_int) -> i16;
        fn fixture_thread_cpu_ns() -> u64;
    }

    const WARMUP_TICKS: u64 = 8192;
    const CHECK_TICKS: u64 = 2048;

    fn value(name: &str) -> u64 {
        std::env::var(name).unwrap().parse().unwrap()
    }

    fn tick(run: &mut Session<'_>, ms: u64) {
        MS.set(ms);
        run.thread.tick();
    }

    fn expect_snapshots(run: &mut Session<'_>, ids: &[u32], south: bool) {
        for (i, slot) in run.slots().into_iter().enumerate() {
            assert_eq!(slot, ids.get(i).copied());
            if slot.is_some() {
                let wanted = if i % 2 == 0 { if south { A } else { 0 } } else { B };
                assert_eq!(run.source.pad(i).unwrap().buttons, wanted);
            } else {
                assert!(run.source.pad(i).is_none());
            }
        }
    }

    fn packet_sum(run: &Session<'_>) -> u64 {
        lock(&run.source.shared.pads).iter().flatten().map(|pad| u64::from(pad.changes)).sum()
    }

    #[test]
    #[ignore = "runs under the fixture's isolated Linux device namespace"]
    fn connected_pads_cpu_ticks() {
        let pads = value("SDL_BENCH_PADS");
        let ticks = value("SDL_BENCH_TICKS");
        assert!(matches!(pads, 1 | 4));
        assert!(ticks >= 4096 && ticks % 8 == 0);
        run_virtual(|run| {
            let ids: Vec<_> = (0..pads as u32).map(|i| {
                let id = attach(i);
                button(i, i % 2, true);
                id
            }).collect();
            tick(run, 0);
            expect_snapshots(run, &ids, true);
            let initial = packet_sum(run);
            for ms in 1..=WARMUP_TICKS {
                tick(run, ms);
            }

            // SAFETY: Each call reads this thread's CPU time from CLOCK_THREAD_CPUTIME_ID.
            let start = unsafe { fixture_thread_cpu_ns() };
            for ms in WARMUP_TICKS + 1..=WARMUP_TICKS + ticks {
                tick(run, ms);
            }
            let end = unsafe { fixture_thread_cpu_ns() };
            assert!(start > 0 && end > start);
            expect_snapshots(run, &ids, true);
            assert_eq!(packet_sum(run), initial);

            // Time the complete production enumeration wrapper separately, with the same
            // virtual pads. The ordinary tick batch above never runs through instrumentation.
            let mut listed = 0u64;
            let enum_start = unsafe { fixture_thread_cpu_ns() };
            for _ in 0..ticks {
                let list = std::hint::black_box(run.thread.api.gamepads().unwrap());
                listed += list.len() as u64;
            }
            let enum_end = unsafe { fixture_thread_cpu_ns() };
            assert!(enum_start > 0 && enum_end > enum_start);
            assert_eq!(listed, ticks * pads);
            assert_eq!(run.thread.api.gamepads().unwrap(), ids);

            // The real SDL API is still used under these call counters. This pass is untimed.
            run.thread.api.get_gamepads = fixture_count_get_gamepads;
            run.thread.api.update_gamepads = fixture_count_update_gamepads;
            run.thread.api.get_gamepad_button = fixture_count_gamepad_button;
            run.thread.api.get_gamepad_axis = fixture_count_gamepad_axis;
            unsafe { fixture_reset_counts() };
            let mut south = true;
            let mut transitions = 0;
            for n in 0..CHECK_TICKS {
                if n % 256 == 0 {
                    south = !south;
                    for i in (0..pads as u32).step_by(2) {
                        button(i, 0, south);
                        transitions += 1;
                    }
                }
                tick(run, WARMUP_TICKS + ticks + 1 + n);
                if n % 256 == 0 {
                    expect_snapshots(run, &ids, south);
                }
            }
            expect_snapshots(run, &ids, true);
            assert_eq!(packet_sum(run) - initial, transitions);
            // SAFETY: The selected indices are all fields of the C fixture's counters.
            let [scans, updates, button_reads, axis_reads] = [0, 1, 2, 3].map(|i| unsafe { fixture_call_count(i) });
            assert_eq!(scans, if cfg!(after) { CHECK_TICKS / 8 } else { CHECK_TICKS });
            assert_eq!(updates, CHECK_TICKS);
            assert_eq!(button_reads, CHECK_TICKS * pads * BUTTONS.len() as u64);
            assert_eq!(axis_reads, CHECK_TICKS * pads * AXES as u64);
            let role = if cfg!(after) { "head" } else { "base" };
            println!("CPU\t{role}\t{pads}\t{ticks}\t{WARMUP_TICKS}\t{}\t{CHECK_TICKS}\t{scans}\t{updates}\t{button_reads}\t{axis_reads}\t{transitions}\t{}", end - start, enum_end - enum_start);
        });
    }
}
