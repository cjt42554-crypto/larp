//! Scoped FP16 decision counts for four compute programs. Normal translation
//! never enters the scope. Its caller owns the diagnostic DXIL, UAV and fence.

use std::cell::RefCell;
use std::collections::{BTreeMap, HashMap};

use super::HostShader;
use super::bitcode::{Attr, Bin, Module, Term, V, pred};
use super::shader::{Shader, flags};
use crate::ShaderError;
use crate::native::{HwStage, NativeProgram};

/// A dedicated raw UAV in ROOT_CBV_SPACE.
pub const SLOT: u8 = 251;
/// Maximum size of each window's GPU buffer, upload and readback.
pub const MAX_BYTES: usize = 8 * 1024 * 1024;
/// Additional bound on static sites, including distinct halves of packed FMA.
pub const MAX_SITES: usize = 4096;
const HEADER_BYTES: usize = 8;
const OVERFLOW: u32 = 1;
const WIDTH_OUTSIDE_PROFILE: u32 = 2;

/// Program hashes by index in the histogram key.
pub const PROGRAMS: [u64; 4] = [
    0xf842_5d3c_03df_62a0,
    0xe457_6c6e_ca0f_8ce3,
    0x0709_e835_6abd_9082,
    0xb22a_16a1_7897_6e1b,
];

#[cfg(test)]
pub(super) const SYNTHETIC_CONTAINER: &[u8] = b"larp-fp16-wave-probe-self-authored-fixture:v1";

/// Widths as reported by D3D12_OPTIONS1. Include every power-of-two width
/// between the bounds, even when a particular PSO fixes a width.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Widths {
    min: u32,
    max: u32,
}

impl Widths {
    pub fn new(min: u32, max: u32) -> Option<Self> {
        (min >= 4 && min <= max && max <= 128 && min.is_power_of_two() && max.is_power_of_two())
            .then_some(Self { min, max })
    }

    fn buckets(width: u32) -> u32 {
        width * (width + 3) / 2
    }

    fn offsets(self) -> impl Iterator<Item = (u32, u32)> {
        (self.min.ilog2()..=self.max.ilog2()).scan(0, |at, n| {
            let width = 1 << n;
            let this = *at;
            *at += Self::buckets(width);
            Some((width, this))
        })
    }

    pub fn bytes_per_site(self) -> usize {
        self.offsets().map(|(w, _)| Self::buckets(w) as usize * 4).sum()
    }
}

/// A dense layout for the atomics that survived optimization of the selected DXIL.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Layout {
    program: u32,
    widths: Widths,
    sites: Vec<u32>,
}

pub type Histogram = BTreeMap<[u32; 4], u32>;

impl Layout {
    pub fn bytes(&self) -> usize {
        HEADER_BYTES + self.widths.bytes_per_site() * self.sites.len()
    }

    pub fn program(&self) -> u32 {
        self.program
    }

    pub fn site_count(&self) -> usize {
        self.sites.len()
    }

    /// Completed visits keyed by [site, physical wave width, active lanes, hits].
    /// Zero visits is a valid empty window. Error flags invalidate every bucket.
    pub fn histogram(&self, words: &[u32]) -> Result<Histogram, &'static str> {
        if words.len() != self.bytes() / 4 {
            return Err("FP16 wave capture readback size mismatch");
        }
        let state = words[1];
        if state & OVERFLOW != 0 {
            return Err("FP16 wave histogram counter overflow");
        }
        if state & WIDTH_OUTSIDE_PROFILE != 0 {
            return Err("FP16 wave width outside the diagnostic layout");
        }
        if state != 0 {
            return Err("FP16 wave capture has an unknown status flag");
        }
        let program = words[0];
        let empty = words[HEADER_BYTES / 4..].iter().all(|&count| count == 0);
        if empty && program == 0 {
            return Ok(Histogram::new());
        }
        if program != 1 << self.program {
            return Err("FP16 wave capture program marker mismatch");
        }
        if empty {
            return Err("FP16 wave capture has a program marker without any counts");
        }
        let mut rows = Histogram::new();
        let mut at = HEADER_BYTES / 4;
        for &site in &self.sites {
            for (width, _) in self.widths.offsets() {
                for active in 1..=width {
                    for hits in 0..=active {
                        let count = words[at];
                        if count != 0 {
                            rows.insert([site, width, active, hits], count);
                        }
                        at += 1;
                    }
                }
            }
        }
        Ok(rows)
    }
}

struct Scope {
    widths: Widths,
    selected: Option<Result<Layout, &'static str>>,
}

thread_local! {
    static CAPTURE: RefCell<Option<Scope>> = const { RefCell::new(None) };
}

/// Runs one ordinary translation and returns the selected form's layout.
pub fn with_capture(
    widths: Widths,
    emit: impl FnOnce() -> Result<HostShader, ShaderError>,
) -> Result<(HostShader, Layout), &'static str> {
    struct Restore(Option<Scope>);

    impl Drop for Restore {
        fn drop(&mut self) {
            CAPTURE.replace(self.0.take());
        }
    }

    let _restore = Restore(CAPTURE.replace(Some(Scope { widths, selected: None })));
    let shader = emit().map_err(|_| "diagnostic translation failed")?;
    let layout = CAPTURE.with_borrow_mut(|scope| scope.as_mut()?.selected.take())
        .ok_or("no eligible FP16 site in this shader form")??;
    Ok((shader, layout))
}

pub(super) fn selected(layout: Option<Result<Layout, &'static str>>) {
    if let Some(layout) = layout {
        CAPTURE.with_borrow_mut(|scope| {
            if let Some(scope) = scope {
                scope.selected = Some(layout);
            }
        });
    }
}

pub(super) struct Probe {
    widths: Widths,
    program: u32,
    calls: Vec<(V, u32)>,
}

impl Probe {
    pub(super) fn new(native: &NativeProgram, hash: u64, lane_pairs: bool) -> Option<Self> {
        let widths = CAPTURE.with_borrow(|scope| scope.as_ref().map(|scope| scope.widths))?;
        if native.stage != HwStage::Cs || lane_pairs {
            return None;
        }
        let program = PROGRAMS.iter().position(|&known| hash == known);
        #[cfg(test)]
        let program = program.or_else(|| {
            let hash_bytes = blake3::hash(SYNTHETIC_CONTAINER);
            let fixture = u64::from_be_bytes(hash_bytes.as_bytes()[..8].try_into().unwrap());
            (hash == fixture).then_some(PROGRAMS.len())
        });
        if native.layout.iter().any(|param| param.slot == SLOT) || native.code.len() >= 1 << 26 {
            return None;
        }
        Some(Self { widths, program: program? as u32, calls: Vec::new() })
    }

    pub(super) fn record(&mut self, s: &mut Shader, block: usize, offset: usize, operation: u32, hit: V) -> usize {
        let site = self.program << 28 | operation << 26 | offset as u32;
        let (atomic, join) = record_wave(s, block, self.widths, self.program, hit);
        self.calls.push((atomic, site));
        join
    }

    pub(super) fn finish(self, module: &mut Module) -> Result<Layout, &'static str> {
        let live = module.fp16_live_calls();
        let mut addresses = HashMap::new();
        let mut already = HashMap::new();
        let mut sites = Vec::new();
        let site_bytes = self.widths.bytes_per_site();
        let limit = MAX_SITES.min((MAX_BYTES - HEADER_BYTES) / site_bytes);
        for (atomic, site) in self.calls {
            if !live.contains(&atomic) {
                continue;
            }
            let index = *already.entry(site).or_insert_with(|| {
                let n = sites.len();
                sites.push(site);
                n
            });
            if index >= limit {
                return Err("FP16 wave site histogram exceeds the diagnostic allocation limit");
            }
            addresses.insert(atomic, (HEADER_BYTES + index * site_bytes) as u32);
        }
        if sites.is_empty() {
            return Err("no eligible FP16 site in this shader form");
        }
        module.fp16_offset_calls(&addresses);
        Ok(Layout { program: self.program, widths: self.widths, sites })
    }
}

/// The decision predicate from the conditional TwoSum experiment for #4184.
/// Power-of-two output scaling shifts the exponent without changing the low mantissa bits.
pub(super) fn needs_residual(s: &mut Shader, block: usize, rtz: bool, omod: u8, bits: V) -> V {
    let exponent = [0, 1 << 23, 2 << 23, -(1 << 23)][usize::from(omod)];
    let before_scale = |word: u32| word.wrapping_add_signed(-exponent);
    let (first, last) = if rtz {
        (0x3380_0000, 0x477f_e000)
    } else {
        (0x3300_0000, 0x477f_f000)
    };
    let abs_mask = s.m.i32(0x7fff_ffff);
    let mag = s.m.bin(block, Bin::And, bits, abs_mask);
    let width = s.m.i32(last - first);
    let first = s.m.i32(before_scale(first));
    let from_first = s.m.bin(block, Bin::Sub, mag, first);
    let in_range = s.m.cmp(block, pred::IULE, from_first, width);
    let mask = s.m.i32(0x1fff);
    let fraction = s.m.bin(block, Bin::And, bits, mask);
    let zero = s.m.i32(0);
    let tail = if rtz {
        zero
    } else {
        let min_normal = s.m.i32(before_scale(0x3880_0000));
        let normal = s.m.cmp(block, pred::IUGE, mag, min_normal);
        let midpoint = s.m.i32(0x1000);
        s.m.select(block, normal, midpoint, zero)
    };
    let on_grid = s.m.cmp(block, pred::EQ, fraction, tail);
    s.m.bin(block, Bin::And, in_range, on_grid)
}


fn atomic(s: &mut Shader, block: usize, h: V, op: u32, byte: V, word: V) -> V {
    let op = s.m.i32(op);
    let undef = s.m.undef(s.t.i32);
    s.op(block, "atomicBinOp.i32", Attr::NoUnwind, s.t.i32, 78, &[h, op, byte, undef, undef, word])
}

/// One atomic increment per wave that reaches this site. Its offset is
/// relative to the site's buckets until the live sites have been numbered.
fn record_wave(s: &mut Shader, block: usize, widths: Widths, program: u32, hit: V) -> (V, usize) {
    s.flags |= flags::WAVE_OPS;
    let yes = s.m.bool(true);
    let active = s.op(block, "waveAllOp", Attr::NoUnwind, s.t.i32, 135, &[yes]);
    let hits = s.op(block, "waveAllOp", Attr::NoUnwind, s.t.i32, 135, &[hit]);
    let width = s.op(block, "waveGetLaneCount", Attr::NoUnwind, s.t.i32, 112, &[]);
    let leader = s.op(block, "waveIsFirstLane", Attr::NoUnwind, s.t.i1, 110, &[]);
    let route = s.m.new_block();
    let count = s.m.new_block();
    let bad_width = s.m.new_block();
    let annotate = s.m.new_block();
    let join = s.m.new_block();
    s.m.terminate(block, Term::CondBr(leader, route, join));

    let invalid = s.m.i32(u32::MAX);
    let mut offset = invalid;
    for (lanes, at) in widths.offsets() {
        let (lanes, at) = (s.m.i32(lanes), s.m.i32(at));
        let matches = s.m.cmp(route, pred::EQ, width, lanes);
        offset = s.m.select(route, matches, at, offset);
    }
    let valid = s.m.cmp(route, pred::NE, offset, invalid);
    s.m.terminate(route, Term::CondBr(valid, count, bad_width));

    let h = s.root_uav_handle(SLOT);
    let (zero, one, two, flag_byte) = (s.m.i32(0), s.m.i32(1), s.m.i32(2), s.m.i32(4));
    let wrong_width = s.m.i32(WIDTH_OUTSIDE_PROFILE);
    atomic(s, bad_width, h, 2, flag_byte, wrong_width);
    s.m.terminate(bad_width, Term::Br(join));

    // The prior rows have 2, 3, ... active cells plus their zero-hit cells.
    // For active = a the number before this row is (a - 1) * (a + 2) / 2.
    let previous = s.m.bin(count, Bin::Sub, active, one);
    let end = s.m.bin(count, Bin::Add, active, two);
    let product = s.m.bin(count, Bin::Mul, previous, end);
    let row = s.m.bin(count, Bin::LShr, product, one);
    let cell = s.m.bin(count, Bin::Add, row, hits);
    let cell = s.m.bin(count, Bin::Add, cell, offset);
    let byte = s.m.bin(count, Bin::Shl, cell, two);
    let increment = atomic(s, count, h, 0, byte, one);
    let wrapped = s.m.cmp(count, pred::EQ, increment, invalid);
    let first = s.m.cmp(count, pred::EQ, increment, zero);
    let note = s.m.bin(count, Bin::Or, first, wrapped);
    s.m.terminate(count, Term::CondBr(note, annotate, join));

    // A wrap invalidates the whole fenced window. A first bucket visit
    // witnesses the writer's program ID, which the CPU checks at retirement.
    let at = s.m.select(annotate, wrapped, flag_byte, zero);
    let overflow = s.m.i32(OVERFLOW);
    let program_bit = s.m.i32(1 << program);
    let word = s.m.select(annotate, wrapped, overflow, program_bit);
    atomic(s, annotate, h, 2, at, word);
    s.m.terminate(annotate, Term::Br(join));
    (increment, join)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bucket_layout_covers_each_active_and_hit_count_once() {
        let widths = Widths::new(4, 128).unwrap();
        let mut visited = Vec::new();
        for (width, start) in widths.offsets() {
            for active in 1..=width {
                for hits in 0..=active {
                    visited.push(start + (active - 1) * (active + 2) / 2 + hits);
                }
            }
        }
        assert!(visited.into_iter().eq(0..(widths.bytes_per_site() / 4) as u32));
        assert_eq!(Widths::new(32, 32).unwrap().bytes_per_site(), 2_240);
        assert_eq!(Widths::new(32, 64).unwrap().bytes_per_site(), 10_816);
        assert_eq!(Widths::new(64, 32), None);
        assert_eq!(Widths::new(24, 64), None);
    }

    #[test]
    fn histogram_recognizes_empty_mismatched_and_overflowed_snapshots() {
        let layout = Layout {
            program: 1,
            widths: Widths::new(32, 64).unwrap(),
            sites: vec![0x1800_0020, 0x1c00_0020],
        };
        let mut words = vec![0; layout.bytes() / 4];
        assert!(layout.histogram(&words).unwrap().is_empty());
        words[3] = 4097;
        assert_eq!(layout.histogram(&words), Err("FP16 wave capture program marker mismatch"));
        words[0] = 3;
        assert_eq!(layout.histogram(&words), Err("FP16 wave capture program marker mismatch"));
        words[0] = 2;
        let high = 2 + layout.widths.bytes_per_site() / 4 + Widths::buckets(32) as usize;
        words[high] = 40_000;
        assert_eq!(
            layout.histogram(&words).unwrap(),
            Histogram::from([([0x1800_0020, 32, 1, 1], 4097), ([0x1c00_0020, 64, 1, 0], 40_000)])
        );
        words[1] = OVERFLOW;
        assert_eq!(layout.histogram(&words), Err("FP16 wave histogram counter overflow"));
        words[1] = WIDTH_OUTSIDE_PROFILE;
        assert_eq!(layout.histogram(&words), Err("FP16 wave width outside the diagnostic layout"));
        words[1] = 0;
        words[3] = 0;
        words[high] = 0;
        assert_eq!(layout.histogram(&words), Err("FP16 wave capture has a program marker without any counts"));
        assert_eq!(layout.histogram(&words[..2]), Err("FP16 wave capture readback size mismatch"));
    }

    #[test]
    fn selected_layout_keeps_unique_reachable_counter_sites() {
        let mut shader = Shader::new(false);
        let entry = shader.entry;
        let live = shader.m.new_block();
        let dead = shader.m.new_block();
        let no = shader.m.bool(false);
        shader.m.terminate(entry, Term::CondBr(no, dead, live));
        let mut probe = Probe {
            widths: Widths::new(32, 32).unwrap(),
            program: 0,
            calls: Vec::new(),
        };
        let dead_join = probe.record(&mut shader, dead, 0x88, 0, no);
        shader.m.terminate(dead_join, Term::Ret);
        let block = probe.record(&mut shader, live, 0x40, 2, no);
        let block = probe.record(&mut shader, block, 0x40, 2, no);
        let block = probe.record(&mut shader, block, 0x40, 3, no);
        shader.m.terminate(block, Term::Ret);
        shader.m.optimise(super::super::bitcode::opt::MODULE);
        let layout = probe.finish(&mut shader.m).unwrap();
        assert_eq!(layout.sites, [0x0800_0040, 0x0c00_0040]);
        assert_eq!(layout.bytes(), 8 + 2 * 2_240);
    }
}
