//! Command-to-first-PCM latency on the real XMA decoder threads.

use super::*;
use std::sync::atomic::AtomicUsize;
use std::sync::mpsc::{Receiver, SyncSender, sync_channel};

const VARIANT: &str = env!("XMA_RESUME_VARIANT");
const AUDIT: bool = option_env!("XMA_RESUME_AUDIT").is_some();
const WATCHDOG: Duration = Duration::from_secs(5);

#[derive(Clone, Copy)]
struct Published {
    epoch: usize,
    at: Instant,
    owner: usize,
}

#[derive(Clone, Copy)]
enum Ticket {
    Idle,
    Armed(usize),
    Published(Published),
}

struct Watch {
    address: u32,
    slot: u32,
    ticket: Mutex<Ticket>,
}

struct Observer {
    watches: Vec<Watch>,
    remaining: AtomicUsize,
    complete: SyncSender<()>,
}

static OBSERVER: OnceLock<Observer> = OnceLock::new();

thread_local! {
    static OWNER: usize = match std::thread::current().name() {
        Some("larp XMA decoder 0") => 0,
        Some("larp XMA decoder 1") => 1,
        name => panic!("unexpected XMA decode thread {name:?}"),
    };
}

impl Observer {
    fn install(streams: &[Stream]) -> Receiver<()> {
        let (complete, receiver) = sync_channel(1);
        let mut watches: Vec<_> = streams.iter().map(|stream| Watch {
            address: stream.output.address,
            slot: stream.slot,
            ticket: Mutex::new(Ticket::Idle),
        }).collect();
        watches.sort_unstable_by_key(|watch| watch.address);
        assert!(watches.windows(2).all(|pair| pair[0].address != pair[1].address));
        assert!(OBSERVER.set(Self { watches, complete, remaining: AtomicUsize::new(0) }).is_ok());
        receiver
    }

    fn watch(&self, address: u32) -> &Watch {
        let index = self.watches.binary_search_by_key(&address, |watch| watch.address)
            .expect("unexpected output ring");
        &self.watches[index]
    }
}

/// Capture the timestamp before test synchronization. Each one-block ring can publish once.
pub(crate) fn after_publish(address: u32) {
    let at = Instant::now();
    let observer = OBSERVER.get().unwrap();
    let watch = observer.watch(address);
    let owner = OWNER.with(|owner| *owner);
    assert_eq!(owner, watch.slot as usize % 2, "unexpected owner for slot {}", watch.slot);
    {
        let mut ticket = lock(&watch.ticket);
        let Ticket::Armed(epoch) = *ticket else { panic!("unarmed or duplicate publication for slot {}", watch.slot) };
        *ticket = Ticket::Published(Published { epoch, at, owner });
    }
    let pending = observer.remaining.fetch_sub(1, Ordering::AcqRel);
    assert!(pending > 0);
    if pending == 1 {
        observer.complete.try_send(()).expect("one batch signal");
    }
}

static UNPARKS: [AtomicUsize; 2] = [const { AtomicUsize::new(0) }; 2];

pub(crate) fn after_unpark(owner: usize) {
    UNPARKS[owner].fetch_add(1, Ordering::Relaxed);
}

fn unpark_counts() -> Option<[usize; 2]> {
    AUDIT.then(|| std::array::from_fn(|i| UNPARKS[i].load(Ordering::Relaxed)))
}

fn all_inactive() {
    assert!(xma().slots.iter().all(|slot| slot.state.load(Ordering::Acquire) == SLOT_INACTIVE));
}

fn prepare_stream(stream: &Stream) {
    {
        let state = xma();
        let slot = &state.slots[stream.slot as usize];
        let voice = lock(&slot.voice);
        assert!(voice.is_none());
        let _ring = lock(&slot.ring);
        let context = state.context(stream.slot).unwrap();
        for word in 0..16 {
            context.set(word, 0);
        }
        // SAFETY: The ring is one block long and its inactive voice has no publisher.
        unsafe { stream.output.pointer.cast::<u8>().write_bytes(0xa5, BLOCK_BYTES) };
    }
    stream.configure(1);
    assert_eq!(stream.sample(1), 0);
}

struct Row {
    slot: u32,
    owner: usize,
    ordinal: usize,
    command: Duration,
    first_pcm: Duration,
    before_return: bool,
}

struct BatchReport {
    epoch: usize,
    stage: &'static str,
    requested_idle: Duration,
    observed_idle: Duration,
    actual_claims: Option<[usize; 2]>,
    rows: Vec<Row>,
}

struct Activation {
    epoch: usize,
    stage: &'static str,
    idle: Duration,
}

fn run_batch(
    streams: &mut [Stream; 4],
    indices: &[usize],
    ready: &Receiver<()>,
    reference: &[u8],
    phase: Activation,
) -> BatchReport {
    let observer = OBSERVER.get().unwrap();
    assert_eq!(observer.remaining.load(Ordering::Acquire), 0);
    assert!(ready.try_recv().is_err());
    all_inactive();
    for &index in indices {
        let stream = &streams[index];
        prepare_stream(stream);
        let mut ticket = lock(&observer.watch(stream.output.address).ticket);
        assert!(matches!(*ticket, Ticket::Idle));
        *ticket = Ticket::Armed(phase.epoch);
    }
    observer.remaining.store(indices.len(), Ordering::Release);
    let idle_start = Instant::now();
    if !phase.idle.is_zero() {
        sleep_until(idle_start + phase.idle);
    }
    let claims_before = unpark_counts();
    let mut calls = [None; 2];
    for (ordinal, &index) in indices.iter().enumerate() {
        let start = Instant::now();
        command(ENABLE_XMA, streams[index].slot, 0);
        calls[ordinal] = Some((start, Instant::now()));
    }
    ready.recv_timeout(WATCHDOG).expect("decoder did not publish the complete activation batch");
    let claims_after = unpark_counts();
    assert_eq!(observer.remaining.load(Ordering::Acquire), 0);
    let observed_idle = calls[0].unwrap().0.duration_since(idle_start);
    let actual_claims = claims_before.zip(claims_after).map(|(before, after)| {
        let delta = std::array::from_fn(|owner| after[owner] - before[owner]);
        for (owner, &claims) in delta.iter().enumerate() {
            let enables = indices.iter().filter(|&&index| streams[index].slot as usize % 2 == owner).count();
            assert!(claims <= enables, "unexpected notification for worker {owner}");
        }
        delta
    });
    let mut rows = Vec::with_capacity(indices.len());
    for (ordinal, &index) in indices.iter().enumerate() {
        let stream = &mut streams[index];
        let (start, returned) = calls[ordinal].unwrap();
        let watch = observer.watch(stream.output.address);
        let event = std::mem::replace(&mut *lock(&watch.ticket), Ticket::Idle);
        let Ticket::Published(event) = event else { panic!("missing event for slot {}", stream.slot) };
        assert_eq!(event.epoch, phase.epoch);
        let first_pcm = event.at.checked_duration_since(start).expect("publication preceded its enable");
        stream.verify_initial_pcm(1, reference);
        rows.push(Row {
            slot: stream.slot,
            owner: event.owner,
            ordinal,
            command: returned.duration_since(start),
            first_pcm,
            before_return: event.at < returned,
        });
        command(DISABLE_XMA, stream.slot, 0);
    }
    all_inactive();
    BatchReport { epoch: phase.epoch, stage: phase.stage, requested_idle: phase.idle, observed_idle, actual_claims, rows }
}

pub(crate) fn run() {
    let args: Vec<_> = std::env::args().skip(1).collect();
    assert_eq!(args.len(), 3, "usage: resume <balanced|even|odd> <warm-batches> <idle-ms>");
    let targets = match args[0].as_str() {
        "balanced" => [2, 3],
        "even" => [2, 4],
        "odd" => [3, 5],
        name => panic!("unknown placement {name}"),
    };
    let batches: usize = args[1].parse().expect("warm batch count");
    let idle_ms: u64 = args[2].parse().expect("idle interval in milliseconds");
    assert!((2..=1000).contains(&batches));
    assert!((10..=500).contains(&idle_ms));
    let packet = synthetic_packet();
    let reference = reference_prefix(&packet, BLOCK_BYTES);
    assert!(reference.iter().any(|&byte| byte != 0xa5));
    let mut streams = [0, 1, targets[0], targets[1]].map(|slot| Stream::new(slot, &packet, 1));
    let _contexts = Contexts::new(6);
    let receiver = Observer::install(&streams);
    let mut reports = Vec::with_capacity(batches + 2);
    for (epoch, stage) in [(1, "cold-first"), (2, "prime-other")] {
        reports.push(run_batch(&mut streams, &[epoch - 1], &receiver, &reference, Activation { epoch, stage, idle: Duration::ZERO }));
    }
    for batch in 0..batches {
        let stage = if batch == 0 { "warm-first" } else { "resume" };
        // Vary the requested wait and command order identically in the two arms.
        // The offset spans a typical coarse timer tick without delaying cold setup.
        let idle = Duration::from_millis(idle_ms) + Duration::from_micros((batch as u64 * 2659) % 19_153);
        let indices = if batch % 2 == 0 { [2, 3] } else { [3, 2] };
        reports.push(run_batch(&mut streams, &indices, &receiver, &reference, Activation { epoch: batch + 3, stage, idle }));
    }
    println!("CONFIG variant={VARIANT} placement={} warm_batches={batches} base_idle_ms={idle_ms} audit={AUDIT}", args[0]);
    for report in reports {
        if let Some([owner0, owner1]) = report.actual_claims {
            println!("WAKE epoch={} stage={} owner0={owner0} owner1={owner1}", report.epoch, report.stage);
        }
        for row in report.rows {
            println!("SAMPLE epoch={} stage={} slot={} owner={} ordinal={} idle_requested_ns={} idle_observed_ns={} command_ns={} enable_to_first_pcm_ns={} published_before_return={}",
                report.epoch, report.stage, row.slot, row.owner, row.ordinal, ns(report.requested_idle), ns(report.observed_idle),
                ns(row.command), ns(row.first_pcm), row.before_return);
        }
    }
    println!("SUMMARY variant={VARIANT} placement={} activations={} workers=2 checked_pcm=true audit={AUDIT}", args[0], 2 + batches * 2);
}
