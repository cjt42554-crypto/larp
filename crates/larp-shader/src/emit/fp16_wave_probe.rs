//! Scoped diagnostic FP16 decision counts for four compute programs.
//! The ordinary runtime never enters this scope. A caller owns the UAV, command queue,
//! and readback. Keep translations made in the scope out of normal shader and PSO caches.

use std::cell::Cell;

use super::bitcode::{Attr, Bin, Term, V, pred};
use super::shader::{Shader, flags};
use crate::native::{HwStage, NativeProgram};

/// Raw UAV binding in `ROOT_CBV_SPACE`. A caller must bind at least [`BUFFER_BYTES`] bytes,
/// zero the buffer before the capture, and read the completed copy after a queue fence.
pub const SLOT: u8 = 251;
/// Maximum wave/site visits per capture window.
pub const CAPACITY: u32 = 4096;
/// Two header dwords followed by four dwords per recorded visit.
pub const HEADER_BYTES: u32 = 8;
pub const RECORD_BYTES: u32 = 16;
pub const BUFFER_BYTES: u32 = HEADER_BYTES + CAPACITY * RECORD_BYTES;
/// Program hashes by index in the recorded site ID.
pub const PROGRAMS: [u64; 4] = [
    0xf842_5d3c_03df_62a0,
    0xe457_6c6e_ca0f_8ce3,
    0x0709_e835_6abd_9082,
    0xb22a_16a1_7897_6e1b,
];

#[cfg(test)]
pub(super) const SYNTHETIC_CONTAINER: &[u8] = b"larp-fp16-wave-probe-self-authored-fixture:v1";

thread_local! {
    static ENABLED: Cell<bool> = const { Cell::new(false) };
}

/// Runs the ordinary emitter with the probe enabled on this thread.
/// Only allowlisted compute shaders whose layouts leave [`SLOT`] available
/// are instrumented. A two-console-lanes-per-host-thread form is ineligible.
pub fn with_capture<R>(emit: impl FnOnce() -> R) -> R {
    struct Restore(bool);

    impl Drop for Restore {
        fn drop(&mut self) {
            ENABLED.set(self.0);
        }
    }

    let _restore = Restore(ENABLED.replace(true));
    emit()
}

pub(super) fn program_for(native: &NativeProgram, hash: u64, lane_pairs: bool) -> Option<u32> {
    if !ENABLED.get() || native.stage != HwStage::Cs || lane_pairs {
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
    program.map(|index| index as u32)
}

/// The top four bits give the program index and the next two give the opcode
/// (FMA, FMAC, packed-low, packed-high). The remainder is the guest code byte offset.
pub(super) fn site(program: u32, operation: u32, offset: usize) -> u32 {
    program << 28 | operation << 26 | offset as u32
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

/// One record per host wave that reaches this site. These are the host-active lanes
/// that would evaluate the conditional arithmetic, including lanes whose write is predicated.
pub(super) fn record_wave(s: &mut Shader, block: usize, site: u32, hit: V) -> usize {
    let (i32t, i1t, void) = (s.t.i32, s.t.i1, s.t.void);
    s.flags |= flags::WAVE_OPS;
    let yes = s.m.bool(true);
    let active = s.op(block, "waveAllOp", Attr::NoUnwind, i32t, 135, &[yes]);
    let hits = s.op(block, "waveAllOp", Attr::NoUnwind, i32t, 135, &[hit]);
    let width = s.op(block, "waveGetLaneCount", Attr::NoUnwind, i32t, 112, &[]);
    let leader = s.op(block, "waveIsFirstLane", Attr::NoUnwind, i1t, 110, &[]);
    let reserve = s.m.new_block();
    let check = s.m.new_block();
    let claim = s.m.new_block();
    let store = s.m.new_block();
    let overflow = s.m.new_block();
    let join = s.m.new_block();
    s.m.terminate(block, Term::CondBr(leader, reserve, join));

    let h = s.root_uav_handle(SLOT);
    let undef = s.m.undef(i32t);
    let (zero, one, or) = (s.m.i32(0), s.m.i32(1), s.m.i32(2));
    let first = s.op(
        reserve,
        "atomicBinOp.i32",
        Attr::NoUnwind,
        i32t,
        78,
        &[h, or, zero, undef, undef, zero],
    );
    s.m.terminate(reserve, Term::Br(check));
    // The counter stops at capacity. Even a dispatch much larger than the
    // buffer cannot wrap the ticket or overwrite earlier records.
    let ticket = s.m.phi(check, i32t);
    let capacity = s.m.i32(CAPACITY);
    let room = s.m.cmp(check, pred::IULT, ticket, capacity);
    s.m.terminate(check, Term::CondBr(room, claim, overflow));
    let next = s.m.bin(claim, Bin::Add, ticket, one);
    let observed = s.op(
        claim,
        "atomicCompareExchange.i32",
        Attr::NoUnwind,
        i32t,
        79,
        &[h, zero, undef, undef, ticket, next],
    );
    let won = s.m.cmp(claim, pred::EQ, observed, ticket);
    s.m.terminate(claim, Term::CondBr(won, store, check));
    s.m.set_phi(ticket, vec![(first, reserve), (observed, claim)]);

    let stride = s.m.i32(RECORD_BYTES);
    let header = s.m.i32(HEADER_BYTES);
    let at = s.m.bin(store, Bin::Mul, ticket, stride);
    let at = s.m.bin(store, Bin::Add, at, header);
    let (site, mask, align) = (s.m.i32(site), s.m.i8(0xf), s.m.i32(4));
    s.op(
        store,
        "rawBufferStore.i32",
        Attr::NoUnwind,
        void,
        140,
        &[h, at, undef, site, width, active, hits, mask, align],
    );
    s.m.terminate(store, Term::Br(join));

    let flag_byte = s.m.i32(4);
    s.op(
        overflow,
        "atomicBinOp.i32",
        Attr::NoUnwind,
        i32t,
        78,
        &[h, or, flag_byte, undef, undef, one],
    );
    s.m.terminate(overflow, Term::Br(join));
    join
}

/// Completed visits by [site ID, host width, host-active lanes, predicate hits].
/// Refuse the entire window when its bounded log overflowed.
pub fn histogram(words: &[u32]) -> Result<std::collections::BTreeMap<[u32; 4], u32>, &'static str> {
    let [count, overflow, records @ ..] = words else {
        return Err("missing FP16 wave capture header");
    };
    if *overflow != 0 || *count > CAPACITY {
        return Err("FP16 wave capture overflow");
    }
    let records = records
        .get(..*count as usize * 4)
        .ok_or("short FP16 wave capture")?;
    let mut result = std::collections::BTreeMap::new();
    for record in records.chunks_exact(4) {
        let key: [u32; 4] = record.try_into().expect("4-dword record");
        let [site, width, active, hits] = key;
        let programs = PROGRAMS.len() + usize::from(cfg!(test));
        if (site >> 28) as usize >= programs
            || site & 3 != 0
            || !(4..=128).contains(&width)
            || !width.is_power_of_two()
            || active == 0
            || active > width
            || hits > active
        {
            return Err("invalid FP16 wave capture record");
        }
        *result.entry(key).or_insert(0) += 1;
    }
    Ok(result)
}
