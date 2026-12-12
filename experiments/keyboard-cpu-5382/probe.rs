use std::cell::{Cell, RefCell};
use std::hint::black_box;
use std::io::{self, Write};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};
use windows_sys::Win32::Foundation::{FILETIME, HWND, LPARAM, LRESULT, WPARAM};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::System::Threading::{GetCurrentThread, GetThreadTimes, SetThreadDescription};
use windows_sys::Win32::UI::Input::KeyboardAndMouse as kb;
use windows_sys::Win32::UI::WindowsAndMessaging as wm;

const PERIOD: Duration = Duration::from_millis(8);
const MOVEMENT: u16 = b'W' as u16;
const HELD: [u16; 4] = [kb::VK_SPACE, b'A' as u16, MOVEMENT, kb::VK_LSHIFT];
const IDLE: u8 = 0;
const FOUR_KEYS: u8 = 1;
const FORWARD: u8 = 2;
const CONTROL: u8 = 3;

thread_local! {
    static KEY_MESSAGES: Cell<u64> = const { Cell::new(0) };
    static EVENT_TIMES: RefCell<Option<Vec<u64>>> = const { RefCell::new(None) };
}

fn nanos(elapsed: Duration) -> u64 {
    elapsed.as_nanos().try_into().unwrap()
}

fn name_thread(name: &str) {
    let wide = name.encode_utf16().chain([0]).collect::<Vec<_>>();
    // SAFETY: a current-thread handle and a terminated UTF-16 name.
    assert!(unsafe { SetThreadDescription(GetCurrentThread(), wide.as_ptr()) } >= 0);
}

fn windows_cpu_ns() -> u64 {
    let (mut created, mut exited, mut kernel, mut user) = Default::default();
    // SAFETY: the four local FILETIME values are writable and independent.
    assert_ne!(unsafe {
        GetThreadTimes(GetCurrentThread(), &mut created, &mut exited, &mut kernel, &mut user)
    }, 0);
    let value = |v: FILETIME| (u64::from(v.dwHighDateTime) << 32) | u64::from(v.dwLowDateTime);
    100 * (value(kernel) + value(user))
}

fn clock_probe() {
    let mut values = (0..2048).map(|_| {
        let start = Instant::now();
        black_box(());
        nanos(start.elapsed())
    }).collect::<Vec<_>>();
    values.sort_unstable();
    let positive = values.iter().copied().find(|&n| n != 0).expect("QPC did not advance");
    let median = values[values.len() / 2];
    let start = Instant::now();
    let before = windows_cpu_ns();
    let mut last = before;
    let mut minimum = u64::MAX;
    while start.elapsed() < Duration::from_millis(45) {
        for n in 0_u64..256 {
            black_box(n.wrapping_mul(31337));
        }
        let now = windows_cpu_ns();
        assert!(now >= last);
        if now > last { minimum = minimum.min(now - last); }
        last = now;
    }
    assert!(minimum < u64::MAX);
    println!("CLOCK {positive} {median} {minimum} {}", last - before);
}

fn tracked_message(message: u32) -> bool {
    matches!(message, wm::WM_KEYDOWN | wm::WM_KEYUP | wm::WM_SYSKEYDOWN | wm::WM_SYSKEYUP)
}

fn route(message: u32, wparam: WPARAM, real: impl FnOnce() -> LRESULT) -> LRESULT {
    let is_key = tracked_message(message);
    let timed = is_key && wparam == usize::from(MOVEMENT)
        && EVENT_TIMES.with(|samples| samples.borrow().is_some());
    let start = timed.then(Instant::now);
    let result = real();
    if let Some(start) = start {
        let elapsed = nanos(start.elapsed());
        EVENT_TIMES.with(|samples| samples.borrow_mut().as_mut().unwrap().push(elapsed));
    }
    if is_key { KEY_MESSAGES.with(|count| count.set(count.get() + 1)); }
    result
}

extern "system" fn title(hwnd: HWND, message: u32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    route(message, wparam, || super::super::lifecycle::window_proc(hwnd, message, wparam, lparam))
}

extern "system" fn presenter(hwnd: HWND, message: u32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    route(message, wparam, || larp_gpu::keyboard_cpu_probe_presenter(hwnd, message, wparam, lparam))
}

fn window(class: &str, proc: wm::WNDPROC, x: i32) -> HWND {
    let class = class.encode_utf16().chain([0]).collect::<Vec<_>>();
    // SAFETY: each class and callback belong to this process.
    unsafe {
        let module = GetModuleHandleW(std::ptr::null());
        assert!(!module.is_null());
        assert_ne!(wm::RegisterClassW(&wm::WNDCLASSW {
            lpfnWndProc: proc,
            hInstance: module,
            lpszClassName: class.as_ptr(),
            ..Default::default()
        }), 0);
        let hwnd = wm::CreateWindowExW(
            0, class.as_ptr(), class.as_ptr(), wm::WS_OVERLAPPEDWINDOW,
            x, 40, 320, 180, std::ptr::null_mut(), std::ptr::null_mut(), module, std::ptr::null(),
        );
        assert!(!hwnd.is_null());
        hwnd
    }
}

fn pump() {
    // SAFETY: dispatch only this thread's own received messages.
    unsafe {
        let mut message = wm::MSG::default();
        while wm::PeekMessageW(&mut message, std::ptr::null_mut(), 0, 0, wm::PM_REMOVE) != 0 {
            wm::TranslateMessage(&message);
            wm::DispatchMessageW(&message);
        }
    }
}

fn until(mut ready: impl FnMut() -> bool) {
    let deadline = Instant::now() + Duration::from_secs(2);
    loop {
        pump();
        if ready() { return; }
        assert!(Instant::now() < deadline, "the isolated window did not receive the expected state");
        thread::sleep(Duration::from_micros(200));
    }
}

fn foreground(hwnd: HWND) -> bool {
    // SAFETY: read the test's desktop and input queue.
    unsafe { wm::GetForegroundWindow() == hwnd && kb::GetFocus() == hwnd }
}

fn focus(hwnd: HWND) {
    // SAFETY: this is a fixture-owned window.
    unsafe {
        wm::ShowWindow(hwnd, wm::SW_SHOW);
        wm::SetForegroundWindow(hwnd);
        kb::SetFocus(hwnd);
    }
    until(|| foreground(hwnd));
}

fn press(hwnd: HWND, vk: u16, down: bool) {
    assert!(foreground(hwnd));
    let before = KEY_MESSAGES.with(Cell::get);
    // SAFETY: the foreground and focus were verified in the private X display.
    unsafe {
        let scan = kb::MapVirtualKeyW(u32::from(vk), kb::MAPVK_VK_TO_VSC_EX);
        assert_ne!(scan & 0xff, 0);
        let flags = if down { 0 } else { kb::KEYEVENTF_KEYUP };
        let flags = if scan >> 8 == 0xe0 { flags | kb::KEYEVENTF_EXTENDEDKEY } else { flags };
        let input = kb::INPUT {
            r#type: kb::INPUT_KEYBOARD,
            Anonymous: kb::INPUT_0 { ki: kb::KEYBDINPUT {
                wVk: vk, wScan: (scan & 0xff) as u16, dwFlags: flags, time: 0, dwExtraInfo: 0,
            }},
        };
        assert_eq!(kb::SendInput(1, &input, size_of::<kb::INPUT>() as i32), 1);
    }
    until(|| {
        // SAFETY: a plain key-state query on the isolated desktop.
        let physical = unsafe { kb::GetAsyncKeyState(i32::from(vk)) < 0 };
        physical == down && KEY_MESSAGES.with(Cell::get) > before
    });
    assert_eq!(KEY_MESSAGES.with(Cell::get), before + 1);
}

fn ask(message: &str) {
    println!("{message}");
    io::stdout().flush().unwrap();
    let mut reply = String::new();
    io::stdin().read_line(&mut reply).unwrap();
    assert_eq!(reply.trim(), "continue");
}

fn sleep_until(target: Instant) {
    while let Some(delay) = target.checked_duration_since(Instant::now()) {
        if delay.is_zero() { break; }
        thread::sleep(delay);
    }
}

fn poll_pattern(code: u8) -> u64 {
    let start = Instant::now();
    if code == CONTROL {
        black_box(code);
        return nanos(start.elapsed());
    }
    let key_states = black_box(super::host::keys());
    let elapsed = nanos(start.elapsed());
    let keys = key_states.iter().map(|key| u16::from(key.virtual_key));
    let expected: &[u16] = match code {
        IDLE => &[],
        FOUR_KEYS => &HELD,
        FORWARD => &[MOVEMENT],
        _ => unreachable!(),
    };
    assert!(keys.eq(expected.iter().copied()), "unexpected GameInput key state for pattern {code}");
    elapsed
}

fn case(
    hwnd: HWND, name: &str, kind: &str, ticks: u32,
    ask_poll: &mpsc::SyncSender<u8>, poll_result: &mpsc::Receiver<u64>,
) {
    let movement = kind == "movement";
    let steady = if kind == "held" { FOUR_KEYS } else if kind == "control" { CONTROL } else { IDLE };
    if steady == FOUR_KEYS {
        for key in HELD { press(hwnd, key, true); }
    }
    for _ in 0..32 {
        ask_poll.send(steady).unwrap();
        black_box(poll_result.recv().unwrap());
    }
    let events = if movement { ticks / 4 } else { 0 };
    let mut times = Vec::with_capacity(ticks as usize);
    let mut lates = Vec::with_capacity(ticks as usize);
    EVENT_TIMES.with(|samples| *samples.borrow_mut() = Some(Vec::with_capacity(events as usize)));
    let before_keys = KEY_MESSAGES.with(Cell::get);

    ask(&format!("BEGIN {name} {kind} {ticks} {events}"));
    let start = Instant::now() + Duration::from_millis(4);
    let mut state = steady;
    for tick in 0..ticks {
        let target = start + PERIOD * tick;
        sleep_until(target);
        lates.push(nanos(target.elapsed()));
        if movement && tick % 4 == 0 {
            let down = tick % 8 == 0;
            press(hwnd, MOVEMENT, down);
            state = if down { FORWARD } else { IDLE };
        } else {
            pump();
        }
        ask_poll.send(state).unwrap();
        times.push(poll_result.recv().unwrap());
    }
    sleep_until(start + PERIOD * ticks);
    let elapsed = nanos(start.elapsed());
    let seen = KEY_MESSAGES.with(Cell::get) - before_keys;
    let events_elapsed = EVENT_TIMES.with(|samples| samples.borrow_mut().take().unwrap());
    assert_eq!(seen, u64::from(events));
    assert_eq!(events_elapsed.len() as u32, events);
    ask(&format!("END {name} {kind} {elapsed} {seen}"));
    for (poll, late) in times.into_iter().zip(lates) {
        println!("POLL {name} {kind} {poll} {late}");
    }
    for elapsed in events_elapsed { println!("CALL {name} {kind} {elapsed}"); }
    if steady == FOUR_KEYS {
        for key in HELD.into_iter().rev() { press(hwnd, key, false); }
    }
    ask_poll.send(IDLE).unwrap();
    poll_result.recv().unwrap();
}

#[test]
#[ignore = "requires the standalone launcher's private Xvfb and scheduler clock collector"]
fn isolated_keyboard_cpu() {
    assert_eq!(std::env::var("KEYBOARD_CPU_PRIVATE").as_deref(), Ok("1"));
    assert_eq!(std::env::var("LARP_CONTROLS").as_deref(), Ok("pad"));
    let ticks = std::env::var("KEYBOARD_CPU_TICKS").unwrap().parse::<u32>().unwrap();
    assert!((32..=512).contains(&ticks) && ticks % 8 == 0);
    let reverse = std::env::var("KEYBOARD_CPU_REVERSE").as_deref() == Ok("1");
    println!("REVISION {}", option_env!("KEYBOARD_CPU_REVISION").unwrap());
    name_thread("kbdbench-ui");
    clock_probe();

    let settings = std::env::current_dir().unwrap().join("cpu-settings.ini");
    std::fs::write(&settings, "; Synthetic settings for the keyboard CPU fixture\n").unwrap();
    crate::settings::load(settings);
    let title = window("KeyboardCpuTitle", Some(title), 40);
    let presenter = window("KeyboardCpuPresenter", Some(presenter), 420);
    let (commands, requests) = mpsc::sync_channel(0);
    let (results, responses) = mpsc::sync_channel(0);
    let (ready, waiting) = mpsc::sync_channel(0);
    let worker = thread::spawn(move || {
        name_thread("kbdbench-poll");
        ready.send(()).unwrap();
        while let Ok(code) = requests.recv() {
            results.send(poll_pattern(code)).unwrap();
        }
    });
    waiting.recv().unwrap();
    let mut windows = [(title, "title"), (presenter, "presenter")];
    if reverse { windows.reverse(); }
    for (hwnd, name) in windows {
        focus(hwnd);
        for kind in ["control", "idle", "held", "movement"] {
            case(hwnd, name, kind, ticks, &commands, &responses);
        }
    }
    drop(commands);
    worker.join().unwrap();
    larp_gpu::on_presenter_message(None);
    // SAFETY: destroy the two fixture-owned windows on their owner thread.
    unsafe {
        assert_ne!(wm::DestroyWindow(presenter), 0);
        assert_ne!(wm::DestroyWindow(title), 0);
    }
    println!("COMPLETE");
}
