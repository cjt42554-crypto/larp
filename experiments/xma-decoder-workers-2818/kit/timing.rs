//! Optional production call-site observations of frame decode to first publication.

use super::*;
use std::cell::Cell;

#[derive(Clone, Copy)]
struct Sample {
    start: Instant,
    published: Instant,
    owner: u32,
}

struct Log {
    slot: u32,
    address: u32,
    samples: Mutex<Vec<Sample>>,
}

static LOGS: OnceLock<Vec<Log>> = OnceLock::new();

thread_local! {
    static IN_FLIGHT: Cell<Option<(u32, Instant)>> = const { Cell::new(None) };
    static WORKER: u32 = {
        let thread = std::thread::current();
        match thread.name() {
            Some("larp XMA decoder" | "larp XMA decoder 0") => 0,
            Some("larp XMA decoder 1") => 1,
            name => panic!("unexpected XMA decode thread {name:?}"),
        }
    };
}

pub(super) fn setup(streams: &[Stream], config: &Config) {
    let measured_blocks = if config.scenario.active() {
        config.ticks * config.batch
    } else {
        0
    };
    let bound = (measured_blocks + 2 * config.ring).div_ceil(PCM_BLOCKS_PER_FRAME) + 2;
    assert!(
        bound * streams.len() <= 250_000,
        "latency event budget exceeded"
    );
    let mut logs: Vec<_> = streams
        .iter()
        .map(|stream| Log {
            slot: stream.slot,
            address: stream.output.address,
            samples: Mutex::new(Vec::with_capacity(bound)),
        })
        .collect();
    logs.sort_unstable_by_key(|log| log.address);
    assert!(LOGS.set(logs).is_ok());
}

pub(crate) fn before_decode(address: u32) {
    let start = Instant::now();
    assert!(
        IN_FLIGHT.replace(Some((address, start))).is_none(),
        "decoded again before publication"
    );
}

pub(crate) fn after_publish(address: u32) {
    let Some((origin, start)) = IN_FLIGHT.take() else {
        return;
    };
    let published = Instant::now();
    assert_eq!(address, origin);
    let logs = LOGS.get().unwrap();
    let index = logs
        .binary_search_by_key(&address, |log| log.address)
        .unwrap();
    let log = &logs[index];
    let owner = WORKER.with(|&owner| owner);
    assert_eq!(owner, if ARM == "head" { log.slot % 2 } else { 0 });
    // Each slot is written by one worker, with no reader until teardown.
    lock(&log.samples).push(Sample {
        start,
        published,
        owner,
    });
}

pub(super) fn report(start: Instant, end: Instant) {
    let show_raw = std::env::var("XMA_PROBE_RAW").as_deref() == Ok("1");
    let mut all = Vec::new();
    let logs = LOGS.get().unwrap();
    for log in logs {
        let samples = lock(&log.samples);
        let mut times = Vec::new();
        let owner = samples.first().map(|sample| sample.owner).unwrap();
        for sample in &*samples {
            if sample.start < start || sample.published > end {
                continue;
            }
            let duration = ns(sample.published.duration_since(sample.start));
            if show_raw {
                println!(
                    "FRAME slot={} worker={owner} start_ns={} decode_to_ring_ns={duration}",
                    log.slot,
                    ns(sample.start.duration_since(start))
                );
            }
            times.push(duration);
        }
        all.extend_from_slice(&times);
        times.sort_unstable();
        println!(
            "LATENCY_SLOT slot={} worker={owner} samples={} decode_to_ring_p50_ns={} decode_to_ring_p95_ns={}",
            log.slot,
            times.len(),
            quantile(&times, 50),
            quantile(&times, 95)
        );
    }
    all.sort_unstable();
    println!(
        "LATENCY samples={} decode_to_ring_p50_ns={} decode_to_ring_p95_ns={}",
        all.len(),
        quantile(&all, 50),
        quantile(&all, 95)
    );
}
