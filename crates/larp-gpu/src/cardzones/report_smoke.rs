// SPDX-License-Identifier: GPL-3.0-or-later
//! Exercise the normal report entry with completed synthetic timestamp sums.

use super::*;
use std::sync::Arc;
use tracing::field::{Field, Visit};
use tracing::span::{Attributes, Id, Record};
use tracing::{Event, Metadata, Subscriber};

#[derive(Default, Clone)]
struct Messages(Arc<Mutex<Vec<String>>>);

impl Subscriber for Messages {
    fn enabled(&self, _: &Metadata<'_>) -> bool { true }
    fn new_span(&self, _: &Attributes<'_>) -> Id { Id::from_u64(1) }
    fn record(&self, _: &Id, _: &Record<'_>) {}
    fn record_follows_from(&self, _: &Id, _: &Id) {}
    fn enter(&self, _: &Id) {}
    fn exit(&self, _: &Id) {}

    fn event(&self, event: &Event<'_>) {
        struct Message<'a>(&'a mut Vec<String>);
        impl Visit for Message<'_> {
            fn record_debug(&mut self, field: &Field, value: &dyn std::fmt::Debug) {
                if field.name() == "message" {
                    self.0.push(format!("{value:?}"));
                }
            }
        }

        event.record(&mut Message(&mut self.0.lock().unwrap()));
    }
}

#[test]
#[ignore = "run alone with LARP_CARD_TIMES enabled; uses the normal report's process-local counters"]
fn the_normal_report_preserves_raw_zones_without_a_host_clock() {
    assert!(times(), "set LARP_CARD_TIMES=1 before starting the test process");
    assert!(crate::host::host_if_initialized().is_none());
    for _ in 0..7 {
        frame();
    }
    sum(crate::queues::GRAPHICS, &[
        Mark { scope: None, name: Cow::Borrowed("compute f8425d3c03df62a0") },
        Mark { scope: None, name: Cow::Borrowed("label [compute 0709e8356abd9082]") },
        Mark { scope: None, name: Cow::Borrowed("compute f8425d3c03df62a0") },
    ], &[50, 66, 66, 70]);
    sum(crate::queues::COMPUTE, &[
        Mark { scope: None, name: Cow::Borrowed("compute b22a16a178976e1b") },
    ], &[100, 119]);
    FULL.store(3, Ordering::Relaxed);
    let sink = Messages::default();
    tracing::subscriber::with_default(sink.clone(), || {
        report();
        report();
    });
    let log = sink.0.lock().unwrap();
    let selected: Vec<_> = log.iter().filter(|line| line.starts_with("selected compute zones (LARP_CARD_TIMES) ")).collect();
    assert_eq!(selected.len(), 2);
    assert_eq!(log.iter().filter(|line| line.starts_with("the card's time by what ran")).count(), 2);
    for expected in [
        r#""frames":7,"marks_not_taken":3"#,
        r#""f8425d3c03df62a0":{"stretches":2,"ticks":20,"longest_ticks":16}"#,
        r#""0709e8356abd9082":{"stretches":1,"ticks":0,"longest_ticks":0}"#,
        r#""b22a16a178976e1b":{"stretches":1,"ticks":19,"longest_ticks":19}"#,
        r#""e4576c6eca0f8ce3":null"#,
    ] {
        assert!(selected[0].contains(expected));
    }
    assert!(selected[1].contains(r#""frames":0,"marks_not_taken":0"#));
    assert_eq!(selected[0].matches(r#""clock_hz":null"#).count(), 2);
    assert_eq!(selected[1].matches(":null").count(), 10);
    println!();
    for (i, line) in selected.into_iter().enumerate() {
        println!("2026-01-01T00:00:0{i}.000000Z INFO larp_gpu::cardzones: {line}");
    }
}
