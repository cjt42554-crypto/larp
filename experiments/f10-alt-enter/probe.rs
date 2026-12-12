use std::cell::RefCell;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::time::{Duration, Instant};

use windows_sys::Win32::Foundation::{HWND, LPARAM, LRESULT, WPARAM};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::UI::Input::KeyboardAndMouse as kb;
use windows_sys::Win32::UI::WindowsAndMessaging as wm;

#[derive(Clone, Copy)]
struct Event {
    window: &'static str,
    message: u32,
    wparam: usize,
    lparam: isize,
    dropped: bool,
}

thread_local! {
    static EVENTS: RefCell<Vec<Event>> = const { RefCell::new(Vec::new()) };
    static DROP_ENTER_RELEASE: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
    static DROP_Q_RELEASE: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
    static ALT_ENTER_STAGE: std::cell::Cell<Option<&'static str>> = const { std::cell::Cell::new(None) };
}

static ALT_ENTER: AtomicUsize = AtomicUsize::new(0);
static BORDERLESS: AtomicBool = AtomicBool::new(false);
const Q: u16 = b'Q' as u16;
const E: u16 = b'E' as u16;

fn key_message(message: u32) -> bool {
    matches!(
        message,
        wm::WM_KEYDOWN | wm::WM_KEYUP | wm::WM_SYSKEYDOWN | wm::WM_SYSKEYUP
    )
}

fn record(window: &'static str, message: u32, wparam: WPARAM, lparam: LPARAM) -> bool {
    let drop = matches!(message, wm::WM_KEYUP | wm::WM_SYSKEYUP)
        && ((wparam == usize::from(Q) && DROP_Q_RELEASE.with(|enabled| enabled.replace(false)))
            || (wparam == usize::from(kb::VK_RETURN)
                && DROP_ENTER_RELEASE.with(|enabled| enabled.replace(false))));
    if key_message(message)
        || matches!(
            message,
            wm::WM_SETFOCUS | wm::WM_KILLFOCUS | wm::WM_ACTIVATE | wm::WM_ACTIVATEAPP
        )
        || (message == wm::WM_SYSCOMMAND && (wparam & 0xfff0) == wm::SC_KEYMENU as usize)
    {
        EVENTS.with(|events| {
            events.borrow_mut().push(Event {
                window,
                message,
                wparam,
                lparam,
                dropped: drop,
            })
        });
    }
    drop
}

extern "system" fn title(hwnd: HWND, message: u32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    if record("title", message, wparam, lparam) {
        return 0;
    }
    let result = super::super::lifecycle::window_proc(hwnd, message, wparam, lparam);
    observe_alt_enter(message, wparam, lparam);
    result
}

extern "system" fn presenter(hwnd: HWND, message: u32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    if record("presenter", message, wparam, lparam) {
        return 0;
    }
    let result = larp_gpu::input_focus_probe_presenter(hwnd, message, wparam, lparam);
    observe_alt_enter(message, wparam, lparam);
    result
}

fn observe_alt_enter(message: u32, wparam: WPARAM, lparam: LPARAM) {
    if message == wm::WM_SYSKEYDOWN
        && wparam == usize::from(kb::VK_RETURN)
        && lparam & (1 << 29) != 0
        && let Some(label) = ALT_ENTER_STAGE.with(|stage| stage.replace(None))
    {
        observe(label);
    }
}

fn window(class: &str, proc: wm::WNDPROC, x: i32) -> HWND {
    let class = class.encode_utf16().chain([0]).collect::<Vec<_>>();
    // SAFETY: all pointers and the registered callback are owned by this fixture.
    unsafe {
        let module = GetModuleHandleW(std::ptr::null());
        assert!(!module.is_null());
        let wc = wm::WNDCLASSW {
            lpfnWndProc: proc,
            hInstance: module,
            lpszClassName: class.as_ptr(),
            ..Default::default()
        };
        assert_ne!(wm::RegisterClassW(&wc), 0);
        let hwnd = wm::CreateWindowExW(
            0,
            class.as_ptr(),
            class.as_ptr(),
            wm::WS_OVERLAPPEDWINDOW,
            x,
            40,
            300,
            180,
            std::ptr::null_mut(),
            std::ptr::null_mut(),
            module,
            std::ptr::null(),
        );
        assert!(!hwnd.is_null());
        hwnd
    }
}

fn pump() {
    // SAFETY: dispatch this thread's own window messages.
    unsafe {
        let mut message = wm::MSG::default();
        while wm::PeekMessageW(&mut message, std::ptr::null_mut(), 0, 0, wm::PM_REMOVE) != 0 {
            wm::TranslateMessage(&message);
            wm::DispatchMessageW(&message);
        }
    }
}

fn until(label: &str, ready: impl Fn() -> bool, on_failure: impl FnOnce()) {
    let deadline = Instant::now() + Duration::from_secs(4);
    loop {
        pump();
        if ready() {
            return;
        }
        if Instant::now() >= deadline {
            on_failure();
            panic!("timed out waiting for {label}");
        }
        std::thread::sleep(Duration::from_millis(1));
    }
}

fn event_start() -> usize {
    EVENTS.with(|events| events.borrow().len())
}

fn with_events<T>(start: usize, f: impl FnOnce(&[Event]) -> T) -> T {
    EVENTS.with(|events| f(&events.borrow()[start..]))
}

fn physical(vk: u16) -> bool {
    // SAFETY: a Win32 query in the isolated desktop.
    unsafe { kb::GetAsyncKeyState(i32::from(vk)) < 0 }
}

fn dump_events(label: &str, start: usize) {
    for event in with_events(start, <[Event]>::to_vec) {
        let flags = ((event.lparam as u64) >> 16) & 0xffff;
        // Window handles are deliberately omitted from the evidence.
        let wparam = if key_message(event.message) || event.message == wm::WM_SYSCOMMAND {
            event.wparam
        } else if event.message == wm::WM_ACTIVATE {
            event.wparam & 0xffff
        } else if event.message == wm::WM_ACTIVATEAPP {
            event.wparam
        } else {
            0
        };
        println!(
            "EVENT {label} {} {:04x} {:02x} {:04x} {}",
            event.window,
            event.message,
            wparam,
            if key_message(event.message) { flags } else { 0 },
            if event.dropped { "withheld" } else { "routed" },
        );
    }
}

fn focus(label: &str, hwnd: HWND, expected: &str) {
    let start = event_start();
    // SAFETY: this is the fixture's own window.
    unsafe {
        wm::ShowWindow(hwnd, wm::SW_SHOW);
        wm::SetForegroundWindow(hwnd);
        kb::SetFocus(hwnd);
    }
    until(
        label,
        || unsafe { wm::GetForegroundWindow() == hwnd && kb::GetFocus() == hwnd },
        || {
            dump_events(label, start);
        },
    );
    assert!(
        with_events(start, |events| events.iter().any(|event| event.window
            == expected
            && event.message == wm::WM_SETFOCUS)),
        "{label}: missing real WM_SETFOCUS"
    );
    dump_events(label, start);
}

fn lose_focus(a: HWND, b: HWND) {
    let start = event_start();
    // SAFETY: hiding the two owned HWNDs makes the fixture relinquish the foreground.
    unsafe {
        wm::ShowWindow(b, wm::SW_HIDE);
        wm::ShowWindow(a, wm::SW_HIDE);
    }
    until(
        "background",
        || unsafe {
            let foreground = wm::GetForegroundWindow();
            foreground != a && foreground != b && kb::GetFocus().is_null()
        },
        || dump_events("background", start),
    );
    assert!(
        with_events(start, |events| events
            .iter()
            .any(|event| event.message == wm::WM_KILLFOCUS && event.wparam == 0)),
        "missing real WM_KILLFOCUS"
    );
    dump_events("background", start);
}

fn generic(vk: u16) -> u16 {
    match vk {
        kb::VK_LSHIFT | kb::VK_RSHIFT => kb::VK_SHIFT,
        kb::VK_LCONTROL | kb::VK_RCONTROL => kb::VK_CONTROL,
        kb::VK_LMENU | kb::VK_RMENU => kb::VK_MENU,
        _ => vk,
    }
}

fn inject(hwnd: HWND, vk: u16, down: bool) {
    // SAFETY: isolated Xvfb and Wine prefix, and the current foreground and
    // keyboard focus must both be the exact owned HWND immediately before SendInput.
    unsafe {
        assert_eq!(wm::GetForegroundWindow(), hwnd);
        assert_eq!(kb::GetFocus(), hwnd);
        let scan = kb::MapVirtualKeyW(u32::from(vk), kb::MAPVK_VK_TO_VSC_EX);
        assert_ne!(scan, 0);
        let flags = if down { 0 } else { kb::KEYEVENTF_KEYUP };
        // Wine SendInput needs this flag to update the right Shift async bit.
        // Its WndProc still gets the ordinary non-E0 scan code 0x36.
        let extended = (scan >> 8) == 0xe0 || vk == kb::VK_RSHIFT;
        let input = kb::INPUT {
            r#type: kb::INPUT_KEYBOARD,
            Anonymous: kb::INPUT_0 {
                ki: kb::KEYBDINPUT {
                    wVk: vk,
                    wScan: (scan & 0xff) as u16,
                    dwFlags: flags
                        | if extended {
                            kb::KEYEVENTF_EXTENDEDKEY
                        } else {
                            0
                        },
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        };
        assert_eq!(kb::SendInput(1, &input, size_of::<kb::INPUT>() as i32), 1);
    }
}

fn send_no_poll(label: &str, hwnd: HWND, vk: u16, down: bool) {
    let start = event_start();
    inject(hwnd, vk, down);
    until(
        label,
        || {
            physical(vk) == down
                && with_events(start, |events| {
                    events.iter().any(|event| {
                        let wanted = if down {
                            [wm::WM_KEYDOWN, wm::WM_SYSKEYDOWN]
                        } else {
                            [wm::WM_KEYUP, wm::WM_SYSKEYUP]
                        };
                        wanted.contains(&event.message)
                            && [usize::from(vk), usize::from(generic(vk))].contains(&event.wparam)
                    })
                })
        },
        || {
            dump_events(label, start);
            println!(
                "TIMEOUT {label} vk={vk:02x} physical={} wanted={down}",
                physical(vk)
            );
        },
    );
    dump_events(label, start);
}

fn send(label: &str, hwnd: HWND, vk: u16, down: bool) {
    send_no_poll(label, hwnd, vk, down);
    observe(label);
}

fn send_alt_enter(label: &'static str, hwnd: HWND, borderless: bool) {
    let start = event_start();
    let before = ALT_ENTER.load(Ordering::Relaxed);
    ALT_ENTER_STAGE.with(|stage| stage.set(Some(label)));
    inject(hwnd, kb::VK_RETURN, true);
    until(
        label,
        || ALT_ENTER.load(Ordering::Relaxed) > before,
        || {
            dump_events(label, start);
        },
    );
    assert!(ALT_ENTER_STAGE.with(|stage| stage.get()).is_none());
    assert_eq!(ALT_ENTER.load(Ordering::Relaxed), before + 1);
    assert_eq!(BORDERLESS.load(Ordering::Relaxed), borderless);
    dump_events(label, start);

    if std::env::var("LARP_FOCUS_POST_DISPATCH").as_deref() == Ok("1") {
        let after_dispatch = match label {
            "title_restore_enter" => Some("title_restore_enter_held_16ms"),
            "presenter_restore_enter" => Some("presenter_restore_enter_held_16ms"),
            _ => None,
        };
        if let Some(held) = after_dispatch {
            std::thread::sleep(Duration::from_millis(16));
            pump();
            assert_eq!(unsafe { wm::GetForegroundWindow() }, hwnd);
            assert!(physical(kb::VK_RETURN) && physical(kb::VK_LMENU));
            observe(held);
        }
    }
}

fn list(keys: impl IntoIterator<Item = u8>) -> String {
    let keys = keys
        .into_iter()
        .map(|key| format!("{key:02x}"))
        .collect::<Vec<_>>()
        .join(",");
    if keys.is_empty() {
        "-".to_owned()
    } else {
        keys
    }
}

fn observe(label: &str) {
    let keys = super::host::keys();
    let pads = [None; super::PADS];
    let (menu, _, _) = super::menu_poll_state(&pads, &keys);
    let blocks_title = super::menu_input(&pads, &keys);
    let (open, tab) = crate::settings::input_focus_probe_tab();
    let physical_keys =
        (0x08..=0xfeu8).filter(|vk| !(0x10..=0x12).contains(vk) && physical(u16::from(*vk)));
    println!(
        "OBS {label} {} {} {menu:04x} {} {open} {tab} {blocks_title}",
        list(physical_keys),
        list(keys.iter().map(|key| key.virtual_key)),
        ALT_ENTER.load(Ordering::Relaxed),
    );
}

#[test]
#[ignore = "requires the isolated Xvfb runner and an independent Wine prefix"]
fn isolated_win32_keyboard_focus() {
    assert_eq!(
        std::env::var("LARP_FOCUS_ISOLATED_DESKTOP").as_deref(),
        Ok("private-xvfb")
    );
    assert_eq!(std::env::var("LARP_IME_DETACH").as_deref(), Ok("0"));
    assert_eq!(std::env::var("LARP_CONTROLS").as_deref(), Ok("pad"));
    println!(
        "REVISION {}",
        option_env!("LARP_FOCUS_BUILD_REVISION").expect("build.sh revision")
    );
    larp_gpu::on_alt_enter(|borderless| {
        BORDERLESS.store(borderless, Ordering::Relaxed);
        ALT_ENTER.fetch_add(1, Ordering::Relaxed);
        crate::settings::input_focus_probe_alt_enter_switched(borderless);
    });
    let path = std::env::current_dir()
        .unwrap()
        .join("isolated-focus-settings.ini");
    std::fs::write(
        &path,
        "; Empty settings generated by the isolated focus test\n",
    )
    .unwrap();
    std::fs::write(path.with_file_name("menu_style.ini"), "style = new\n").unwrap();
    crate::settings::load(path);
    let title = window("LarpFocusFixtureTitle", Some(title), 40);
    let presenter = window("LarpFocusFixturePresenter", Some(presenter), 420);

    focus("startup", title, "title");
    observe("startup");
    send("ordinary_down", title, u16::from(b'A'), true);
    send("ordinary_up", title, u16::from(b'A'), false);
    send("plain_enter_down", title, kb::VK_RETURN, true);
    send("plain_enter_up", title, kb::VK_RETURN, false);
    for (vk, down, up) in [
        (kb::VK_LSHIFT, "left_shift_down", "left_shift_up"),
        (kb::VK_RSHIFT, "right_shift_down", "right_shift_up"),
        (kb::VK_LCONTROL, "left_ctrl_down", "left_ctrl_up"),
        (kb::VK_RCONTROL, "right_ctrl_down", "right_ctrl_up"),
        (kb::VK_LMENU, "left_alt_down", "left_alt_up"),
        (kb::VK_RMENU, "right_alt_down", "right_alt_up"),
    ] {
        send(down, title, vk, true);
        send(up, title, vk, false);
    }
    send("held_start", title, u16::from(b'H'), true);
    focus("handoff", presenter, "presenter");
    observe("handoff");
    send(
        "held_release_other_window",
        presenter,
        u16::from(b'H'),
        false,
    );

    send("presenter_f10_down", presenter, kb::VK_F10, true);
    send("presenter_f10_up", presenter, kb::VK_F10, false);
    send("q_before_background", presenter, Q, true);
    lose_focus(title, presenter);
    observe("background");
    focus("reactivate", title, "title");
    observe("reactivate");
    send("q_after_reactivate_up", title, Q, false);
    send("title_f10_down", title, kb::VK_F10, true);
    send("title_f10_up", title, kb::VK_F10, false);
    send("title_reopen_f10_down", title, kb::VK_F10, true);
    send("title_reopen_f10_up", title, kb::VK_F10, false);
    send("q_after_f10_down", title, Q, true);
    send("q_after_f10_up", title, Q, false);
    send("e_after_f10_down", title, E, true);
    send("e_after_f10_up", title, E, false);
    send("title_close_f10_down", title, kb::VK_F10, true);
    send("title_close_f10_up", title, kb::VK_F10, false);

    // A distinct negative control: post forged key messages to this HWND.
    let start = event_start();
    assert!(!physical(E));
    unsafe {
        assert_ne!(
            wm::PostMessageW(title, wm::WM_KEYDOWN, usize::from(E), 1 | (0x12 << 16)),
            0
        );
    }
    until(
        "forged_down",
        || {
            with_events(start, |events| {
                events
                    .iter()
                    .any(|event| event.message == wm::WM_KEYDOWN && event.wparam == usize::from(E))
            })
        },
        || dump_events("forged_down", start),
    );
    dump_events("forged_down", start);
    observe("forged_down");

    // A distinct negative control: send a real release into our own WndProc
    // but deliberately withhold that single Windows message from production.
    send("swallowed_q_down", title, Q, true);
    DROP_Q_RELEASE.with(|enabled| enabled.set(true));
    send("swallowed_q_up", title, Q, false);
    assert!(!DROP_Q_RELEASE.with(std::cell::Cell::get));
    lose_focus(title, presenter);
    observe("swallowed_background");
    focus("swallowed_reactivate", title, "title");
    observe("swallowed_reactivate");

    // Select each owned window as the real fullscreen target, without swap chains.
    for (hwnd, name, labels) in [
        (
            title,
            "title",
            [
                "title_before_alt",
                "title_alt",
                "title_alt_enter",
                "title_enter_up",
                "title_alt_up",
                "title_restore_alt",
                "title_restore_enter",
                "title_restore_enter_up",
                "title_restore_alt_up",
            ],
        ),
        (
            presenter,
            "presenter",
            [
                "presenter_before_alt",
                "presenter_alt",
                "presenter_alt_enter",
                "presenter_enter_up",
                "presenter_alt_up",
                "presenter_restore_alt",
                "presenter_restore_enter",
                "presenter_restore_enter_up",
                "presenter_restore_alt_up",
            ],
        ),
    ] {
        if unsafe { wm::GetForegroundWindow() } != hwnd {
            focus(labels[0], hwnd, name);
        }
        larp_gpu::input_focus_probe_shown_in(hwnd);
        let before = ALT_ENTER.load(Ordering::Relaxed);
        send(labels[1], hwnd, kb::VK_LMENU, true);
        send_alt_enter(labels[2], hwnd, true);
        send(labels[3], hwnd, kb::VK_RETURN, false);
        send(labels[4], hwnd, kb::VK_LMENU, false);
        assert_eq!(ALT_ENTER.load(Ordering::Relaxed), before + 1);
        send(labels[5], hwnd, kb::VK_LMENU, true);
        send_alt_enter(labels[6], hwnd, false);
        send(labels[7], hwnd, kb::VK_RETURN, false);
        send(labels[8], hwnd, kb::VK_LMENU, false);
        assert_eq!(ALT_ENTER.load(Ordering::Relaxed), before + 2);
    }

    // A pending reset gives us a visible menu action with a positive control.
    // All settings are synthetic and local to this test process.
    check_fullscreen_menu(title, "title");
    check_fullscreen_menu(presenter, "presenter");

    for (hwnd, name) in [(title, "title"), (presenter, "presenter")] {
        check_release_before_poll(hwnd, name);
        check_focus_gap(hwnd, name, title, presenter);
        check_simultaneous_pad(hwnd, name);
    }
    check_non_shown_window(title, presenter);

    larp_gpu::input_focus_probe_shown_in(std::ptr::null_mut());
    larp_gpu::on_presenter_message(None);
    unsafe {
        assert_ne!(wm::DestroyWindow(presenter), 0);
        assert_ne!(wm::DestroyWindow(title), 0);
    }
}

fn menu_observation(window: &str, stage: &str) {
    let preserved = crate::settings::gamma_preserved();
    let pending = crate::settings::input_focus_probe_reset_pending();
    assert_eq!(preserved, pending, "{window}/{stage}: stored option disagrees with confirmation");
    println!("GAMMA {window} {stage} {preserved}");
    let keys = super::host::keys();
    let (actions, _, _) = super::menu_poll_state(&[None; super::PADS], &keys);
    println!(
        "MENU {window} {stage} {} {actions:04x} {} {} {}",
        list(keys.iter().map(|key| key.virtual_key)),
        crate::settings::input_focus_probe_reset_pending(),
        ALT_ENTER.load(Ordering::Relaxed),
        BORDERLESS.load(Ordering::Relaxed),
    );
}

fn check_fullscreen_menu(hwnd: HWND, name: &str) {
    if unsafe { wm::GetForegroundWindow() } != hwnd {
        focus("fullscreen_menu_focus", hwnd, name);
    }
    larp_gpu::input_focus_probe_shown_in(hwnd);

    send("fullscreen_menu_prep_alt", hwnd, kb::VK_LMENU, true);
    send_alt_enter("fullscreen_menu_prepare_borderless", hwnd, true);
    send("fullscreen_menu_prep_enter_up", hwnd, kb::VK_RETURN, false);
    send("fullscreen_menu_prep_alt_up", hwnd, kb::VK_LMENU, false);

    send("fullscreen_menu_open", hwnd, kb::VK_F10, true);
    send("fullscreen_menu_open_up", hwnd, kb::VK_F10, false);
    assert!(crate::settings::input_focus_probe_tab().0);
    crate::settings::prepare_gamma();
    send("fullscreen_menu_reset", hwnd, u16::from(b'F'), true);
    send("fullscreen_menu_reset_up", hwnd, u16::from(b'F'), false);
    assert!(crate::settings::input_focus_probe_reset_pending());
    menu_observation(name, "pending");

    send("fullscreen_menu_alt", hwnd, kb::VK_LMENU, true);
    let before = ALT_ENTER.load(Ordering::Relaxed);
    send_alt_enter("fullscreen_menu_restore_windowed", hwnd, false);
    menu_observation(name, "initial");

    let start = event_start();
    send("fullscreen_menu_repeat_enter", hwnd, kb::VK_RETURN, true);
    assert!(with_events(start, |events| events.iter().any(|event| {
        event.window == name
            && event.message == wm::WM_SYSKEYDOWN
            && event.wparam == usize::from(kb::VK_RETURN)
            && event.lparam & (1 << 30) != 0
    })));
    assert_eq!(ALT_ENTER.load(Ordering::Relaxed), before + 1);
    menu_observation(name, "repeat");

    // Releasing Alt first can expose a still held Enter on the next menu poll.
    send("fullscreen_menu_alt_up_first", hwnd, kb::VK_LMENU, false);
    assert!(physical(kb::VK_RETURN));
    menu_observation(name, "alt_released");
    let withhold_enter_release =
        std::env::var("LARP_FOCUS_WITHHOLD_ENTER").as_deref() == Ok("1");
    DROP_ENTER_RELEASE.with(|flag| flag.set(withhold_enter_release));
    send("fullscreen_menu_enter_up", hwnd, kb::VK_RETURN, false);
    assert!(!DROP_ENTER_RELEASE.with(std::cell::Cell::get));
    menu_observation(name, "released");
    assert_eq!(ALT_ENTER.load(Ordering::Relaxed), before + 1);

    if !crate::settings::input_focus_probe_reset_pending() {
        crate::settings::prepare_gamma();
        send("fullscreen_menu_rearm", hwnd, u16::from(b'F'), true);
        send("fullscreen_menu_rearm_up", hwnd, u16::from(b'F'), false);
    }
    assert!(crate::settings::input_focus_probe_reset_pending());
    send("fullscreen_menu_plain_enter", hwnd, kb::VK_RETURN, true);
    menu_observation(name, "plain_enter");
    assert!(!crate::settings::input_focus_probe_reset_pending());
    assert_eq!(ALT_ENTER.load(Ordering::Relaxed), before + 1);
    send("fullscreen_menu_plain_enter_up", hwnd, kb::VK_RETURN, false);

    crate::settings::prepare_gamma();
    send("fullscreen_menu_for_pad", hwnd, u16::from(b'F'), true);
    send("fullscreen_menu_for_pad_up", hwnd, u16::from(b'F'), false);
    assert!(crate::settings::input_focus_probe_reset_pending());
    let mut pads = [None; super::PADS];
    pads[0] = Some(super::PadState { buttons: super::A, ..Default::default() });
    assert!(super::menu_input(&pads, &[]));
    assert!(!crate::settings::input_focus_probe_reset_pending());
    let (menu, _, _) = super::menu_poll_state(&pads, &[]);
    assert!(!crate::settings::gamma_preserved());
    println!("GAMMA {name} pad_a false");
    println!(
        "MENU {name} pad_a - {menu:04x} false {} {}",
        ALT_ENTER.load(Ordering::Relaxed),
        BORDERLESS.load(Ordering::Relaxed),
    );
    send("fullscreen_menu_close", hwnd, kb::VK_F10, true);
    send("fullscreen_menu_close_up", hwnd, kb::VK_F10, false);
    assert!(!crate::settings::input_focus_probe_tab().0);
}

fn arm_windowed_restore(hwnd: HWND, name: &str) -> usize {
    if unsafe { wm::GetForegroundWindow() } != hwnd {
        focus("edge_focus_setup", hwnd, name);
    }
    larp_gpu::input_focus_probe_shown_in(hwnd);
    send("edge_setup_alt", hwnd, kb::VK_LMENU, true);
    send_alt_enter("edge_setup_borderless", hwnd, true);
    send("edge_setup_enter_up", hwnd, kb::VK_RETURN, false);
    send("edge_setup_alt_up", hwnd, kb::VK_LMENU, false);
    open_reset_confirmation(hwnd);
    ALT_ENTER.load(Ordering::Relaxed)
}

fn open_reset_confirmation(hwnd: HWND) {
    send("edge_open_menu", hwnd, kb::VK_F10, true);
    send("edge_open_menu_up", hwnd, kb::VK_F10, false);
    assert!(crate::settings::input_focus_probe_tab().0);
    send("edge_arm_reset", hwnd, u16::from(b'F'), true);
    send("edge_arm_reset_up", hwnd, u16::from(b'F'), false);
    assert!(crate::settings::input_focus_probe_reset_pending());
}

fn close_menu(hwnd: HWND) {
    send("edge_close_menu", hwnd, kb::VK_F10, true);
    send("edge_close_menu_up", hwnd, kb::VK_F10, false);
    assert!(!crate::settings::input_focus_probe_tab().0);
}

fn edge_poll(window: &str, stage: &str, pad_a: bool) {
    let keys = super::host::keys();
    let mut pads = [None; super::PADS];
    if pad_a {
        pads[0] = Some(super::PadState { buttons: super::A, ..Default::default() });
    }
    let (actions, _, _) = super::menu_poll_state(&pads, &keys);
    let before = crate::settings::input_focus_probe_reset_pending();
    assert!(super::menu_input(&pads, &keys));
    let after = crate::settings::input_focus_probe_reset_pending();
    println!(
        "EDGE {window} {stage} {} {actions:04x} {before} {after} {} {}",
        list(keys.iter().map(|key| key.virtual_key)),
        ALT_ENTER.load(Ordering::Relaxed),
        BORDERLESS.load(Ordering::Relaxed),
    );
}

fn check_release_before_poll(hwnd: HWND, name: &str) {
    let before = arm_windowed_restore(hwnd, name);
    // WndProc sees the complete chord. The input consumer is deliberately
    // descheduled until Alt has lifted, so its first sample sees Enter.
    send_no_poll("edge_late_alt_down", hwnd, kb::VK_LMENU, true);
    send_no_poll("edge_late_enter_down", hwnd, kb::VK_RETURN, true);
    send_no_poll("edge_late_alt_up", hwnd, kb::VK_LMENU, false);
    assert_eq!(ALT_ENTER.load(Ordering::Relaxed), before + 1);
    assert!(!BORDERLESS.load(Ordering::Relaxed));
    assert!(physical(kb::VK_RETURN) && !physical(kb::VK_LMENU));
    assert!(crate::settings::input_focus_probe_reset_pending());
    edge_poll(name, "release_before_first_poll", false);
    send("edge_late_enter_up", hwnd, kb::VK_RETURN, false);
    close_menu(hwnd);
}

fn check_focus_gap(hwnd: HWND, name: &str, title: HWND, presenter: HWND) {
    let before = arm_windowed_restore(hwnd, name);
    send("edge_gap_alt_down", hwnd, kb::VK_LMENU, true);
    send_alt_enter("edge_gap_enter_down", hwnd, false);
    assert_eq!(ALT_ENTER.load(Ordering::Relaxed), before + 1);
    send("edge_gap_alt_up", hwnd, kb::VK_LMENU, false);
    edge_poll(name, "before_focus_loss", false);

    lose_focus(title, presenter);
    edge_poll(name, "background_poll", false);
    focus("edge_gap_focus_return", hwnd, name);
    assert!(physical(kb::VK_RETURN) && !physical(kb::VK_LMENU));
    edge_poll(name, "focus_return_enter_held", false);
    assert_eq!(ALT_ENTER.load(Ordering::Relaxed), before + 1);
    send("edge_gap_enter_up", hwnd, kb::VK_RETURN, false);
    close_menu(hwnd);
}

fn check_simultaneous_pad(hwnd: HWND, name: &str) {
    let before = arm_windowed_restore(hwnd, name);
    send_no_poll("edge_pad_alt_down", hwnd, kb::VK_LMENU, true);
    send_no_poll("edge_pad_enter_down", hwnd, kb::VK_RETURN, true);
    assert_eq!(ALT_ENTER.load(Ordering::Relaxed), before + 1);
    assert!(physical(kb::VK_RETURN) && physical(kb::VK_LMENU));
    edge_poll(name, "simultaneous_pad_a", true);
    assert!(!crate::settings::input_focus_probe_reset_pending());
    send("edge_pad_enter_up", hwnd, kb::VK_RETURN, false);
    send("edge_pad_alt_up", hwnd, kb::VK_LMENU, false);
    close_menu(hwnd);
}

fn check_non_shown_window(title: HWND, presenter: HWND) {
    if unsafe { wm::GetForegroundWindow() } != title {
        focus("edge_unshown_focus", title, "title");
    }
    larp_gpu::input_focus_probe_shown_in(presenter);
    open_reset_confirmation(title);
    let before = ALT_ENTER.load(Ordering::Relaxed);
    send_no_poll("edge_unshown_alt_down", title, kb::VK_LMENU, true);
    send_no_poll("edge_unshown_enter_down", title, kb::VK_RETURN, true);
    assert_eq!(ALT_ENTER.load(Ordering::Relaxed), before);
    edge_poll("title", "not_fullscreen_target", false);
    send("edge_unshown_enter_up", title, kb::VK_RETURN, false);
    send("edge_unshown_alt_up", title, kb::VK_LMENU, false);
    close_menu(title);
}
