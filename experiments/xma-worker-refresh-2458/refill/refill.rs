//! Observe the exact APU block ordinals freed and subsequently published.

use super::*;

pub(super) struct Release {
    pub at: Instant,
    pub accepted: usize,
    pub read: usize,
    pub write: usize,
    pub writable: bool,
}

#[derive(Clone, Copy)]
struct Publication {
    at: Instant,
    write: usize,
    owner: u32,
}

struct Log {
    address: u32,
    publications: Mutex<Vec<Publication>>,
}

static LOGS: OnceLock<Vec<Log>> = OnceLock::new();

thread_local! {
    static OWNER: u32 = {
        let thread = std::thread::current();
        match thread.name() {
            Some("larp XMA decoder" | "larp XMA decoder 0") => 0,
            Some("larp XMA decoder 1") => 1,
            name => panic!("unexpected XMA producer {name:?}"),
        }
    };
}

fn capacity(config: &Config) -> usize {
    let refill_blocks = if config.scenario.active() {
        config.ticks * config.ring.min(config.batch)
    } else {
        0
    };
    config.ring + refill_blocks
}

pub(super) fn check_budget(config: &Config) {
    let voices = config.voices as usize;
    assert!(
        config.ticks * voices <= 500_000,
        "release observation budget exceeded"
    );
    assert!(
        capacity(config) * voices <= 2_000_000,
        "publication observation budget exceeded"
    );
}

pub(super) fn setup(streams: &[Stream], config: &Config) {
    let mut logs: Vec<_> = streams
        .iter()
        .map(|stream| Log {
            address: stream.output.address,
            publications: Mutex::new(Vec::with_capacity(capacity(config))),
        })
        .collect();
    logs.sort_unstable_by_key(|log| log.address);
    assert!(LOGS.set(logs).is_ok());
}

pub(crate) fn after_publish(address: u32, write: usize) {
    let at = Instant::now();
    let logs = LOGS.get().unwrap();
    let index = logs
        .binary_search_by_key(&address, |log| log.address)
        .unwrap();
    let owner = OWNER.with(|&owner| owner);
    let mut publications = lock(&logs[index].publications);
    assert!(publications.len() < publications.capacity());
    publications.push(Publication { at, write, owner });
}

pub(super) fn wait_for_refill(streams: &[Stream], config: &Config, end: Instant) {
    if config.scenario.active() {
        let deadline = end + Duration::from_secs(5);
        while streams
            .iter()
            .any(|stream| stream.sample(config.ring) != config.ring)
        {
            assert!(
                Instant::now() < deadline,
                "timed out waiting for all accepted blocks to refill"
            );
            // Ticks are finished and the production workers can still refill.
            std::thread::sleep(Duration::from_millis(1));
        }
    }
}

#[derive(Default)]
struct Summary {
    first_ns: Vec<u64>,
    last_ns: Vec<u64>,
    requests: usize,
    partial: usize,
    accepted_blocks: usize,
    paired_blocks: usize,
    tail_blocks: usize,
    first_in_tail: usize,
    last_in_tail: usize,
    last_tail_ns: u64,
}

impl Summary {
    fn merge(&mut self, slot: &Self) {
        self.first_ns.extend_from_slice(&slot.first_ns);
        self.last_ns.extend_from_slice(&slot.last_ns);
        self.requests += slot.requests;
        self.partial += slot.partial;
        self.accepted_blocks += slot.accepted_blocks;
        self.paired_blocks += slot.paired_blocks;
        self.tail_blocks += slot.tail_blocks;
        self.first_in_tail += slot.first_in_tail;
        self.last_in_tail += slot.last_in_tail;
        self.last_tail_ns = self.last_tail_ns.max(slot.last_tail_ns);
    }

    fn fields(&mut self) -> String {
        self.first_ns.sort_unstable();
        self.last_ns.sort_unstable();
        format!(
            "accepted_requests={} partial_requests={} paired_requests={} unpaired_requests={} accepted_blocks={} paired_blocks={} unpaired_blocks={} first_p50_ns={} first_p95_ns={} last_p50_ns={} last_p95_ns={} tail_published_blocks={} first_in_tail={} last_in_tail={} tail_last_publish_ns={}",
            self.requests,
            self.partial,
            self.first_ns.len(),
            self.requests - self.first_ns.len(),
            self.accepted_blocks,
            self.paired_blocks,
            self.accepted_blocks - self.paired_blocks,
            quantile(&self.first_ns, 50),
            quantile(&self.first_ns, 95),
            quantile(&self.last_ns, 50),
            quantile(&self.last_ns, 95),
            self.tail_blocks,
            self.first_in_tail,
            self.last_in_tail,
            self.last_tail_ns
        )
    }
}

fn offset_ns(at: Instant, start: Instant) -> i64 {
    if at >= start {
        ns(at.duration_since(start)) as i64
    } else {
        -(ns(start.duration_since(at)) as i64)
    }
}

fn pair_slot(
    stream: &Stream,
    config: &Config,
    publications: &[Publication],
    start: Instant,
    end: Instant,
    show_raw: bool,
) -> Summary {
    let slot = stream.slot;
    let expected_owner = if ARM == "head" { slot % 2 } else { 0 };
    let ring = config.ring;
    let active = config.scenario.active();
    let expected_total = ring + if active { stream.taken } else { 0 };
    assert_eq!(
        publications.len(),
        expected_total,
        "all expected publications at slot {slot}"
    );
    let mut summary = Summary::default();
    for (index, publication) in publications.iter().enumerate() {
        assert_eq!(publication.owner, expected_owner);
        assert_eq!(publication.write, index % ring);
        assert!(index == 0 || publication.at >= publications[index - 1].at);
        if index < ring {
            assert!(publication.at <= start);
        }
        if publication.at > end {
            summary.tail_blocks += 1;
            summary.last_tail_ns = ns(publication.at.duration_since(end));
        }
        if show_raw {
            println!(
                "PUBLICATION slot={slot} worker={} seq={} write={} at_ns={}",
                publication.owner,
                index + 1,
                publication.write,
                offset_ns(publication.at, start)
            );
        }
    }

    let mut released_blocks = 0;
    for (index, request) in stream.releases.iter().enumerate() {
        assert!(start <= request.at && request.at <= end);
        assert_eq!(request.read, released_blocks % ring);
        assert!(request.read < ring && request.write < ring);
        let seen = if request.writable {
            (request.write + ring - request.read) % ring
        } else {
            assert_eq!(request.read, request.write);
            ring
        };
        assert_eq!(request.accepted, seen.min(config.batch));
        assert_ne!(request.accepted, 0);
        summary.requests += 1;
        summary.partial += usize::from(request.accepted < config.batch);
        summary.accepted_blocks += request.accepted;

        // Zero-based publication indexes. The first `ring` entries were
        // prefill and every subsequent entry consumes one vacancy in order.
        let first = ring + released_blocks;
        let last = first + request.accepted - 1;
        released_blocks += request.accepted;
        let mut latency = ("NA".to_string(), "NA".to_string());
        if active {
            let first_at = publications[first].at;
            let last_at = publications[last].at;
            assert_eq!(publications[first].write, request.read);
            assert_eq!(
                publications[last].write,
                (request.read + request.accepted - 1) % ring
            );
            assert!(request.at <= first_at && first_at <= last_at);
            let first_ns = ns(first_at.duration_since(request.at));
            let last_ns = ns(last_at.duration_since(request.at));
            summary.first_ns.push(first_ns);
            summary.last_ns.push(last_ns);
            summary.paired_blocks += request.accepted;
            summary.first_in_tail += usize::from(first_at > end);
            summary.last_in_tail += usize::from(last_at > end);
            if show_raw {
                latency = (first_ns.to_string(), last_ns.to_string());
            }
        }
        if show_raw {
            println!(
                "RELEASE slot={slot} request={} at_ns={} read={} write={} writable={} accepted={} first_seq={} last_seq={} first_ns={} last_ns={}",
                index + 1,
                offset_ns(request.at, start),
                request.read,
                request.write,
                u32::from(request.writable),
                request.accepted,
                first + 1,
                last + 1,
                latency.0,
                latency.1
            );
        }
    }
    assert_eq!(released_blocks, stream.taken);
    summary
}

pub(super) fn report(streams: &[Stream], config: &Config, start: Instant, end: Instant) {
    let logs = LOGS.get().unwrap();
    let show_raw = std::env::var("XMA_REFILL_RAW").as_deref() == Ok("1");
    let mut total = Summary::default();
    // Context teardown has waited for any outstanding production pass.
    for stream in streams {
        let index = logs
            .binary_search_by_key(&stream.output.address, |log| log.address)
            .unwrap();
        let publications = lock(&logs[index].publications);
        let mut slot = pair_slot(stream, config, &publications, start, end, show_raw);
        println!("REFILL_SLOT slot={} {}", stream.slot, slot.fields());
        total.merge(&slot);
    }
    println!(
        "REFILL active={} raw={} prefill_per_slot={} {}",
        config.scenario.active(),
        show_raw,
        config.ring,
        total.fields()
    );
}
