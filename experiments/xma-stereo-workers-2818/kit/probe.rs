//! Standalone synthetic consumer of the production XMA output rings.

use super::*;
use std::time::Duration;

#[path = "metrics.rs"]
mod metrics;
#[cfg(feature = "probe-latency")]
#[path = "timing.rs"]
pub(super) mod timing;

const ARM: &str = env!("XMA_PROBE_ARM");
const RATE: u32 = 48_000;
const CHANNELS: usize = 2;
const FRAME_BITS: usize = 226;
const LOOP_START: u32 = 32;
const PCM_FRAMES_PER_BLOCK: usize = SAMPLES_PER_BLOCK / CHANNELS;
const PCM_BLOCKS_PER_FRAME: usize = xma::FRAME_SAMPLES / PCM_FRAMES_PER_BLOCK;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Scenario {
    Idle,
    Balanced,
    Even,
    Odd,
    Starved,
}

impl Scenario {
    fn parse(name: &str) -> Self {
        match name {
            "idle" => Self::Idle,
            "balanced" => Self::Balanced,
            "even" => Self::Even,
            "odd" => Self::Odd,
            "starved" => Self::Starved,
            _ => panic!("unknown scenario {name:?}"),
        }
    }

    fn slot(self, ordinal: u32) -> u32 {
        match self {
            Self::Even => ordinal * 2,
            Self::Odd => ordinal * 2 + 1,
            _ => ordinal,
        }
    }

    fn active(self) -> bool {
        !matches!(self, Self::Idle | Self::Starved)
    }
}

struct Config {
    name: String,
    scenario: Scenario,
    ticks: usize,
    voices: u32,
    ring: usize,
    batch: usize,
    period_us: Option<u64>,
}

impl Config {
    fn parse() -> Self {
        let args: Vec<_> = std::env::args().skip(1).collect();
        if args.len() < 5 || args.len() > 6 {
            eprintln!(
                "usage: probe <idle|balanced|even|odd|starved> <ticks> <voices> <ring-blocks> <batch-blocks> [period-us]"
            );
            std::process::exit(2);
        }
        let config = Self {
            scenario: Scenario::parse(&args[0]),
            name: args[0].clone(),
            ticks: args[1].parse().expect("ticks"),
            voices: args[2].parse().expect("voices"),
            ring: args[3].parse().expect("ring-blocks"),
            batch: args[4].parse().expect("batch-blocks"),
            period_us: args.get(5).map(|p| p.parse().expect("period-us")),
        };
        assert!((1..=30_000).contains(&config.ticks));
        assert!((1..=128).contains(&config.voices));
        assert!((1..=31).contains(&config.ring));
        assert!((1..=config.ring).contains(&config.batch));
        assert!(
            config
                .period_us
                .is_none_or(|us| (1..=1_000_000).contains(&us))
        );
        assert!(config.offset(config.ticks) <= Duration::from_secs(600));
        if config.scenario == Scenario::Starved {
            assert!(config.ticks * config.batch > config.ring);
        }
        config
    }

    fn offset(&self, ticks: usize) -> Duration {
        let n = ticks as u64;
        let ns = self.period_us.map_or_else(
            || n * self.batch as u64 * PCM_FRAMES_PER_BLOCK as u64 * 1_000_000_000 / u64::from(RATE),
            |us| n * us * 1000,
        );
        Duration::from_nanos(ns)
    }
}

struct ApuBuffer {
    pointer: *mut c_void,
    address: u32,
}

impl ApuBuffer {
    fn new(bytes: usize) -> Self {
        let (mut pointer, mut address) = (std::ptr::null_mut(), 0);
        assert_eq!(
            ApuAlloc(&mut pointer, &mut address, bytes as u32, 0x800, 1),
            S_OK
        );
        assert_eq!(address % xma::PACKET_BYTES as u32, 0);
        Self { pointer, address }
    }

    fn input(packet: &[u8; xma::PACKET_BYTES]) -> Self {
        let buffer = Self::new(packet.len());
        // SAFETY: The new buffer has exactly one packet of disjoint storage.
        unsafe {
            std::ptr::copy_nonoverlapping(packet.as_ptr(), buffer.pointer.cast(), packet.len())
        };
        buffer
    }
}

impl Drop for ApuBuffer {
    fn drop(&mut self) {
        ApuFree(self.pointer);
    }
}

struct Contexts;

impl Contexts {
    fn new(count: u32) -> Self {
        let mut request = ShapeContexts {
            counts: [0, 0, 0, 0, count, 0],
            arrays: [std::ptr::null_mut(); 6],
            apu: [0; 6],
        };
        assert_eq!(AcpHalAllocateShapeContexts(&mut request), S_OK);
        Self
    }
}

impl Drop for Contexts {
    fn drop(&mut self) {
        assert_eq!(AcpHalReleaseShapeContexts(), S_OK);
    }
}

fn synthetic_packet() -> [u8; xma::PACKET_BYTES] {
    let hex: Vec<_> = include_str!("active-stereo.hex")
        .bytes()
        .filter(|byte| !byte.is_ascii_whitespace())
        .collect();
    let frame: Vec<_> = hex
        .chunks_exact(2)
        .map(|pair| u8::from_str_radix(std::str::from_utf8(pair).unwrap(), 16).unwrap())
        .collect();
    assert_eq!(hex.len(), frame.len() * 2);
    let bits = (usize::from(frame[0]) << 7) | (usize::from(frame[1]) >> 1);
    assert_eq!(bits, FRAME_BITS);
    assert_eq!(frame.len(), bits.div_ceil(8));
    let mut packet = [0xff; xma::PACKET_BYTES];
    packet[..4].copy_from_slice(&(1u32 << 26).to_be_bytes());
    packet[4..4 + frame.len()].copy_from_slice(&frame);
    let tail = LOOP_START as usize + bits - 1;
    packet[tail / 8] &= !(0x80 >> (tail % 8));
    packet
}

fn reference_prefix(packet: &[u8], byte_count: usize) -> Vec<u8> {
    let frame = xma::read_frame(packet, LOOP_START as usize).expect("synthetic frame");
    assert_eq!(frame.bits, FRAME_BITS);
    assert!(frame.next.is_none());
    let mut decoder = xma::Decoder::new(CHANNELS, RATE);
    let mut samples = Vec::new();
    while samples.len() * 2 < byte_count {
        let old_len = samples.len();
        decoder
            .decode(&frame.data, frame.bits, &mut samples)
            .unwrap();
        assert_eq!(samples.len() - old_len, xma::FRAME_SAMPLES * CHANNELS);
    }
    let bytes: Vec<_> = samples
        .into_iter()
        .flat_map(i16::to_le_bytes)
        .take(byte_count)
        .collect();
    assert!(
        bytes.iter().any(|&byte| byte != 0),
        "fixture prefix is silent"
    );
    bytes
}

fn stereo_counts(bytes: &[u8]) -> [usize; 3] {
    let (pairs, remainder) = bytes.as_chunks::<4>();
    assert!(remainder.is_empty(), "partial stereo PCM pair");
    let mut counts = [0; 3];
    for &[a, b, c, d] in pairs {
        let left = i16::from_le_bytes([a, b]);
        let right = i16::from_le_bytes([c, d]);
        counts[0] += usize::from(left != 0);
        counts[1] += usize::from(right != 0);
        counts[2] += usize::from(left != right);
    }
    counts
}

fn command(code: u32, slot: u32, blocks: u32) {
    let words = [slot, blocks];
    assert!(xma_command(code, |i| words.get(i).copied()));
}

fn available(words: ContextWords, size: usize) -> usize {
    let read = words.field(9, 0, 5) as usize;
    let write = words.field(0, 27, 5) as usize;
    assert!(read < size && write < size);
    if words.field(1, 31, 1) == 0 {
        assert_eq!(read, write);
        size
    } else {
        (write + size - read) % size
    }
}

struct Stream {
    slot: u32,
    input: ApuBuffer,
    output: ApuBuffer,
    taken: usize,
    misses: usize,
    empty: usize,
    min_available: usize,
    max_deficit: usize,
    initial_frames: usize,
}

impl Stream {
    fn new(slot: u32, packet: &[u8; xma::PACKET_BYTES], ring: usize) -> Self {
        Self {
            slot,
            input: ApuBuffer::input(packet),
            output: ApuBuffer::new(ring * BLOCK_BYTES),
            taken: 0,
            misses: 0,
            empty: 0,
            min_available: ring,
            max_deficit: 0,
            initial_frames: 0,
        }
    }

    fn configure(&self, size: usize) {
        let hardware = xma();
        let context = hardware.context(self.slot).unwrap();
        let _ring = lock(&hardware.slots[self.slot as usize].ring);
        // One packet of stereo input at 48 kHz. Use the context's infinite loop
        // mode over all four subframes so steady state never reaches EOS.
        context.set(0, 1 | (255 << 12) | (1 << 20) | ((size as u32) << 22));
        context.set(1, (3 << 12) | (3 << 27) | (((CHANNELS - 1) as u32) << 29) | (1 << 31));
        context.set(3, LOOP_START);
        context.set(4, LOOP_START);
        context.set(5, self.input.address);
        context.set(7, self.output.address);
    }

    fn sample(&self, size: usize) -> usize {
        let hardware = xma();
        let context = hardware.context(self.slot).unwrap();
        let ring = lock(&hardware.slots[self.slot as usize].ring);
        available(context.snapshot(&ring), size)
    }

    fn verify_initial_pcm(&mut self, size: usize, expected: &[u8]) {
        let hardware = xma();
        let context = hardware.context(self.slot).unwrap();
        let slot = &hardware.slots[self.slot as usize];
        let voice = lock(&slot.voice);
        let voice = voice.as_ref().unwrap();
        let ring = lock(&slot.ring);
        let words = context.snapshot(&ring);
        assert_eq!(available(words, size), size);
        assert_eq!(words.field(9, 0, 5), 0);
        assert_eq!(words.channels(), CHANNELS);
        assert_eq!(words.rate(), RATE);
        assert_eq!(voice.trace.produced, size * PCM_FRAMES_PER_BLOCK);
        assert_eq!(voice.trace.bad_frames, 0);
        assert!(!voice.ended);
        self.initial_frames = voice.trace.frames as usize;
        assert_eq!(self.initial_frames, size.div_ceil(PCM_BLOCKS_PER_FRAME));
        // SAFETY: The prefix is wholly inside the allocated ring. A full
        // ring cannot be overwritten before its sole consumer advances it.
        let pcm =
            unsafe { std::slice::from_raw_parts(self.output.pointer.cast::<u8>(), expected.len()) };
        assert_eq!(pcm, expected, "initial PCM at slot {}", self.slot);
        let [left, right, different] = stereo_counts(pcm);
        assert!(left > 0 && right > 0 && different > 0,
                "slot {} stereo PCM: left={left}, right={right}, unequal={different}", self.slot);
    }

    fn consumer_tick(&mut self, size: usize, request: usize) -> usize {
        let seen = self.sample(size);
        let accepted = seen.min(request);
        let deficit = request - accepted;
        self.min_available = self.min_available.min(seen);
        self.max_deficit = self.max_deficit.max(deficit);
        self.misses += usize::from(deficit != 0);
        self.empty += usize::from(accepted == 0);
        self.taken += accepted;
        if accepted != 0 {
            // Production trusts the command's block count. The decoder can
            // add blocks since the snapshot but cannot move the read index.
            command(ADVANCE_XMA_READ, self.slot, accepted as u32);
        }
        deficit
    }

    fn finish(&self, config: &Config) {
        let hardware = xma();
        let context = hardware.context(self.slot).unwrap();
        let slot = &hardware.slots[self.slot as usize];
        let voice = lock(&slot.voice);
        let ring = lock(&slot.ring);
        let words = context.snapshot(&ring);
        let remaining = available(words, config.ring);
        assert_eq!(ring.blocks, self.taken);
        assert_eq!(words.field(9, 0, 5) as usize, self.taken % config.ring);
        let demand = if config.scenario == Scenario::Idle {
            0
        } else {
            config.ticks * config.batch
        };
        let (published, frames) = if let Some(voice) = voice.as_ref() {
            assert!(config.scenario.active());
            let produced = voice.trace.produced / PCM_FRAMES_PER_BLOCK;
            assert_eq!(produced, self.taken + remaining);
            assert_eq!(
                voice.trace.frames as usize,
                produced.div_ceil(PCM_BLOCKS_PER_FRAME)
            );
            assert_eq!(voice.trace.bad_frames, 0);
            assert!(voice.trace.peak > 0);
            assert!(!voice.ended);
            (produced, voice.trace.frames as usize)
        } else {
            assert!(!config.scenario.active());
            assert_eq!(config.ring, self.taken + remaining);
            (config.ring, self.initial_frames)
        };
        if config.scenario == Scenario::Starved {
            assert_eq!(self.taken, config.ring);
            assert_eq!(remaining, 0);
            assert_eq!(self.misses, config.ticks - config.ring / config.batch);
        }
        println!(
            "VOICE slot={} demand={demand} delivered={} missing={} underruns={} empty_ticks={} min_available_observed={} max_deficit={} published_total={published} good_frames_total={frames} ring_blocks_after_phase={remaining}",
            self.slot,
            self.taken,
            demand - self.taken,
            self.misses,
            self.empty,
            self.min_available,
            self.max_deficit
        );
    }
}

fn sleep_until(target: Instant) {
    loop {
        let wait = target.saturating_duration_since(Instant::now());
        if wait.is_zero() {
            return;
        }
        std::thread::sleep(wait);
    }
}

fn ns(duration: Duration) -> u64 {
    duration.as_nanos().try_into().unwrap()
}

fn quantile(sorted: &[u64], percentile: usize) -> String {
    if sorted.is_empty() {
        return "NA".into();
    }
    sorted[(sorted.len() * percentile).div_ceil(100) - 1].to_string()
}

pub(crate) fn run() {
    let config = Config::parse();
    let initial_threads = metrics::memory().threads;
    let packet = synthetic_packet();
    let expected = reference_prefix(&packet, config.ring.min(8) * BLOCK_BYTES);
    let mut streams: Vec<_> = (0..config.voices)
        .map(|i| Stream::new(config.scenario.slot(i), &packet, config.ring))
        .collect();
    // Release the context array before dropping its still-live backing buffers.
    let contexts = Contexts::new(2 * config.voices);
    #[cfg(feature = "probe-latency")]
    timing::setup(&streams, &config);
    for stream in &streams {
        stream.configure(config.ring);
    }
    for stream in &streams {
        command(ENABLE_XMA, stream.slot, 0);
    }
    let warm_deadline = Instant::now() + Duration::from_secs(5);
    while streams
        .iter()
        .any(|stream| stream.sample(config.ring) != config.ring)
    {
        assert!(
            Instant::now() < warm_deadline,
            "rings did not fill during setup"
        );
        std::thread::sleep(Duration::from_millis(1));
    }
    for stream in &mut streams {
        stream.verify_initial_pcm(config.ring, &expected);
        if !config.scenario.active() {
            command(DISABLE_XMA, stream.slot, 0);
        }
    }

    let mut deadline_late_ns = Vec::with_capacity(config.ticks);
    let mut ticks_late_one_period = 0;
    let mut underrun_ticks = 0;
    let before = metrics::memory();
    let workers = before.threads - initial_threads;
    assert_eq!(workers, if ARM == "head" { 2 } else { 1 });
    let cpu_before = metrics::cpu_ns();
    let start = Instant::now();
    if config.scenario == Scenario::Idle {
        sleep_until(start + config.offset(config.ticks));
    } else {
        for tick in 1..=config.ticks {
            let deadline = start + config.offset(tick);
            sleep_until(deadline);
            let lateness = Instant::now().saturating_duration_since(deadline);
            deadline_late_ns.push(ns(lateness));
            ticks_late_one_period += usize::from(lateness >= config.offset(1));
            let mut deficit = 0;
            let count = streams.len();
            // Rotate the first-served stream to avoid permanently favoring
            // one slot when a whole batch of voices is due at the same time.
            for ordinal in 0..count {
                deficit +=
                    streams[(tick - 1 + ordinal) % count].consumer_tick(config.ring, config.batch);
            }
            underrun_ticks += usize::from(deficit != 0);
        }
    }
    let end = Instant::now();
    let cpu_ns = metrics::cpu_ns() - cpu_before;
    let after = metrics::memory();
    assert_eq!(after.threads, before.threads);
    let wall_ns = ns(end.duration_since(start));
    let delivered: usize = streams.iter().map(|stream| stream.taken).sum();
    let slot_underruns: usize = streams.iter().map(|stream| stream.misses).sum();
    let demand = if config.scenario == Scenario::Idle {
        0
    } else {
        config.ticks * config.batch * streams.len()
    };
    deadline_late_ns.sort_unstable();
    let worst_late = deadline_late_ns.last().copied();
    let priority = std::env::var("LARP_XMA_PRIORITY")
        .ok()
        .and_then(|value| value.trim().parse::<i32>().ok())
        .map_or(1, |value| value.clamp(-2, 2));
    println!(
        "RUN arm={ARM} commit={} target={} scenario={} workers={workers} voices={} contexts={} ring={} batch={} ticks={} nominal_period_ns={} period_overridden={} latency_hooks={} rate_hz={RATE} channels={CHANNELS} audio_lock={} requested_win_priority={priority}",
        env!("XMA_PROBE_COMMIT"),
        env!("XMA_PROBE_TARGET"),
        config.name,
        config.voices,
        2 * config.voices,
        config.ring,
        config.batch,
        config.ticks,
        ns(config.offset(1)),
        config.period_us.is_some(),
        cfg!(feature = "probe-latency"),
        audio_lock()
    );
    println!(
        "PHASE wall_ns={wall_ns} process_cpu_ns={cpu_ns} process_cpu_pct={:.6} rss_before_bytes={} rss_after_bytes={} lifetime_peak_rss_before_bytes={} lifetime_peak_rss_after_bytes={} preflight_pcm_bytes_per_voice={} demand={demand} delivered={delivered} missing={} slot_underruns={slot_underruns} underrun_ticks={underrun_ticks} dispatch_late_p50_ns={} dispatch_late_p95_ns={} dispatch_late_max_ns={} dispatch_late_at_least_period={ticks_late_one_period}",
        100.0 * cpu_ns as f64 / wall_ns as f64,
        before.rss,
        after.rss,
        before.peak,
        after.peak,
        expected.len(),
        demand - delivered,
        quantile(&deadline_late_ns, 50),
        quantile(&deadline_late_ns, 95),
        worst_late.map_or_else(|| "NA".into(), |v| v.to_string())
    );
    for stream in &streams {
        stream.finish(&config);
    }
    drop(contexts);
    #[cfg(feature = "probe-latency")]
    timing::report(start, end);
}
