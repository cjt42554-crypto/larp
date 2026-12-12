//! Simulated endpoints running the production queue, SDL sender and HID serializer.
#![allow(dead_code)]

use std::collections::BTreeMap;
use std::sync::{Arc, Mutex};
use tracing::field::{Field, Visit};
use tracing::Event;
use tracing_subscriber::layer::{Context, SubscriberExt};
use tracing_subscriber::{EnvFilter, Layer};

type Fields = BTreeMap<&'static str, String>;

#[derive(Default)]
struct Visitor(Fields);
impl Visit for Visitor {
    fn record_debug(&mut self, f: &Field, value: &dyn std::fmt::Debug) {
        self.0.insert(f.name(), format!("{value:?}"));
    }
    fn record_str(&mut self, f: &Field, value: &str) {
        self.0.insert(f.name(), value.to_owned());
    }
}

#[derive(Clone, Default)]
struct Sink(Arc<Mutex<Vec<Fields>>>);
impl<S: tracing::Subscriber> Layer<S> for Sink {
    fn on_event(&self, event: &Event<'_>, _: Context<'_, S>) {
        assert_eq!(event.metadata().target(), "larp_hle::rumble_probe");
        let mut visitor = Visitor::default();
        event.record(&mut visitor);
        self.0.lock().unwrap().push(visitor.0);
    }
}

mod gameinput {
    use std::ffi::c_void;
    use std::sync::atomic::{AtomicU64, Ordering};
    use std::sync::{Arc, Mutex, MutexGuard};
    use std::time::{Duration, Instant};

    #[cfg(feature = "diagnostics")]
    #[path = __PROBE_PATH__]
    mod rumble_probe;

    const PADS: usize = 4;

    fn lock<T>(data: &Mutex<T>) -> MutexGuard<'_, T> {
        data.lock().unwrap()
    }

    type Rumbler = Box<dyn FnMut(usize, u16, u16)>;
    struct Hub {
        rumble: [AtomicU64; PADS],
        rumbler: Mutex<Rumbler>,
    }

    impl Hub {
__HUB_RUMBLE__
    }

    struct Device<'a> {
        index: usize,
        hub: &'a Hub,
    }
    impl Device<'_> {
        fn hub(&self) -> &Hub {
            self.hub
        }
    }
    mod stats {
        pub fn rumble(_: std::time::Duration) {}
    }

__ENTRY__

    mod playstation {
        pub fn enabled() -> bool { false }
        pub fn set_levels(_: f32, _: f32) { panic!("fixture does not use adaptive triggers"); }

__SONY__
__TRIGGERS__
__CRC__
__REPORT__

        pub(super) mod host {
            use super::*;
            pub fn build_and_capture(bluetooth: bool, wanted: (u16, u16)) -> Vec<u8> {
                let kind = Sony::DualSense;
                let reports = Reports { output: if bluetooth { 547 } else { 63 } };
                let outgoing_triggers = Triggers::default();
                let lightbar = None;
__BEFORE_NATIVE_WRITE__
                report
            }
            struct Reports { output: usize }
        }
    }

    mod sdl {
        use super::*;
        type Callback = unsafe extern "C" fn(*mut c_void, u16, u16, u32) -> bool;
        const RUMBLE_RESEND: Duration = Duration::from_secs(1);
        const RUMBLE_HOLD_MS: u32 = 2000;

        struct Api { rumble_gamepad: Callback }
        impl Api {
            fn error(&self) -> &'static str { panic!("fake SDL always accepts the call"); }
        }
        struct Pad {
            gamepad: *mut c_void,
            rumble: Option<((u16, u16), Instant)>,
        }
        pub(super) struct Thread {
            api: Api,
            shared: Arc<Shared>,
            pads: [Option<Pad>; PADS],
            rumble_refused: bool,
        }

        impl Thread {
__SDL_RUMBLE__
            pub(super) fn accept(shared: Arc<Shared>, callback: Callback) -> Self {
                Self {
                    api: Api { rumble_gamepad: callback },
                    shared,
                    pads: [Some(Pad { gamepad: std::ptr::null_mut(), rumble: None }), None, None, None],
                    rumble_refused: false,
                }
            }

            pub(super) fn send_rumble(&mut self) { self.rumble(); }
        }
    }

    #[derive(Default)]
    struct Shared { rumble: Mutex<[Option<(u16, u16)>; PADS]> }

    thread_local! {
        static OBSERVED: std::cell::RefCell<Vec<(u16, u16, u32)>> = const { std::cell::RefCell::new(Vec::new()) };
    }

    unsafe extern "C" fn accept_rumble(_: *mut c_void, low: u16, high: u16, duration: u32) -> bool {
        OBSERVED.with_borrow_mut(|events| events.push((low, high, duration)));
        true
    }

    pub fn exercise() {
        let shared = Arc::new(Shared::default());
        let sdl_send = Arc::clone(&shared);
        let hub = Hub {
            rumble: [const { AtomicU64::new(0) }; PADS],
            rumbler: Mutex::new(Box::new(move |slot, low, high| lock(&sdl_send.rumble)[slot] = Some((low, high)))),
        };
        let device = Device { index: 0, hub: &hub };
        let mut sdl = sdl::Thread::accept(shared, accept_rumble);
        let steps = [
            (0.0, 0.0, 0, 0),
            (0.125, 0.25, 8191, 16383),
            (0.125, 0.25, 8191, 16383),
            (1.25, -0.25, 65535, 0),
            (0.0, 0.0, 0, 0),
        ];
        for (low, high, wanted_low, wanted_high) in steps {
            set_rumble(&device, &[low, high, 0.0, 0.0]);
            hub.rumble();
            sdl.send_rumble();
            let sent = OBSERVED.with_borrow_mut(|events| events.pop().unwrap());
            assert_eq!(sent, (wanted_low, wanted_high, if (wanted_low, wanted_high) == (0, 0) { 0 } else { 2000 }));
            for bluetooth in [false, true] {
                let report = playstation::host::build_and_capture(bluetooth, (sent.0, sent.1));
                let common = if bluetooth { 3 } else { 1 };
                assert_eq!((report[common + 3], report[common + 2]), ((sent.0 >> 8) as u8, (sent.1 >> 8) as u8));
            }
            hub.rumble();
        }
    }
}

fn main() {
    let level = std::env::args().nth(1).expect("choose on or off");
    assert!(matches!(level.as_str(), "on" | "off"));
    let filter = if level == "on" { "info,larp_hle::rumble_probe=trace" } else { "info,larp=debug" };
    let sink = Sink::default();
    let subscriber = tracing_subscriber::registry().with(EnvFilter::try_new(filter).unwrap()).with(sink.clone())
        .with(tracing_subscriber::fmt::layer().with_target(true).with_writer(std::io::stderr));
    tracing::subscriber::with_default(subscriber, gameinput::exercise);
    let events = sink.0.lock().unwrap();
    let expect_diagnostics = cfg!(feature = "diagnostics") && level == "on";
    if expect_diagnostics {
        assert_eq!(events.len(), 12, "{events:#?}");
        for channel in ["queue", "sdl", "native_usb", "native_bluetooth"] {
            let chosen: Vec<_> = events.iter().filter(|e| e["channel"] == channel).collect();
            assert_eq!(chosen.len(), 3);
            for (event, low, high) in [(chosen[0], 8191, 16383), (chosen[1], 65535, 0), (chosen[2], 0, 0)] {
                assert_eq!(event["low"], low.to_string());
                assert_eq!(event["high"], high.to_string());
                if channel.starts_with("native") {
                    assert_eq!(event.len(), 8, "{event:#?}");
                    assert_eq!(event["flag0_vibration"], "3");
                    assert_eq!(event["flag2_vibration"], "0");
                    assert_eq!(event["motor_left"], (low >> 8).to_string());
                    assert_eq!(event["motor_right"], (high >> 8).to_string());
                } else {
                    assert_eq!(event.len(), 4, "{event:#?}");
                }
                println!("{event:?}");
            }
        }
    } else {
        assert!(events.is_empty(), "{events:#?}");
        println!("no samples emitted");
    }
}
