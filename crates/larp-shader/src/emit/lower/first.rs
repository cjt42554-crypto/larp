//! Full-EXEC first-lane broadcasts in complete wave64 compute groups.
//! This path uses logical group coordinates. Physical host lane order is immaterial.

use super::super::sites::Synthetic;
use super::{
    Attr, Bin, EXEC, Fields, FxHashMap, Lower, MEETING_MODE, Operand, Program, Readers, Reg,
    Shader, V, Value, Why, pred,
};

/// Materialize a single dword at the last store. Let L be the guest leader.
/// All arithmetic wraps at 32 bits. The stored result in lane i is either
/// local[L] or base[i] + (local[L] - base[L]). The base is an exact SSA value,
/// even if the guest has since reused its register.
#[derive(Clone, Copy)]
struct FinalRead {
    output: Value,
    base: Option<Value>,
    loads: bool,
}

#[derive(Clone, Copy)]
enum Form {
    Exact(Value), // every lane agrees with the original
    Literal,
    Wave,          // the original result is shared by the guest wave
    Offset(Value), // the original is an exact input plus a shared dword
    Head,          // agreement only at L
}

/// Count dependent reads of loads or non-replayable integer operations.
/// The estimate is used only for cost. No distinct count for shared subtrees.
#[derive(Clone, Copy, Default)]
struct Cost {
    depth: u8,
    blocked: bool,
}

impl FinalRead {
    /// FirstReads has excluded masks, guards, other lane operations and scalar
    /// escapes. Each first read is the identity at L. The integer instructions
    /// below therefore stay exact at L under any nesting of reads. Track which
    /// results can also be reconstructed everywhere else. Leave all addresses
    /// and all inputs to operations outside this algebra alone.
    fn plan(p: &Program) -> Option<Self> {
        use Form::*;
        let insts = &p.blocks[0].insts;
        if !insts
            .iter()
            .any(|i| matches!(i.name(), "v_bfrev_b32" | "buffer_load_dword"))
        {
            return None;
        }
        let mut facts = FxHashMap::<Value, (Form, Cost)>::default();
        let mut loads = false;
        let mut output = None;
        for inst in insts {
            let name = inst.name();
            if name == "s_endpgm" {
                continue;
            }
            if output.is_some() {
                return None; // only a terminal store
            }
            let read = |reg| {
                let x = inst.read(reg)?;
                Some(
                    facts
                        .get(&x)
                        .copied()
                        .unwrap_or((Exact(x), Cost::default())),
                )
            };
            let src = |op: &Operand| match *op {
                Operand::Vector { reg, dwords: 1 } => read(Reg::V(reg)),
                Operand::Scalar {
                    code: c @ 0..=105,
                    dwords: 1,
                } => read(Reg::S(c)),
                Operand::Const(128..=208 | 240..=248) | Operand::Literal(_) => {
                    Some((Literal, Cost::default()))
                }
                _ => None,
            };
            let changed = |x| matches!(facts.get(x), Some((Wave | Offset(_) | Head, _)));
            match &inst.fields {
                Fields::Valu(v) => {
                    if v.sdwa.is_some()
                        || v.dpp.is_some()
                        || v.carry.is_some()
                        || v.abs != 0
                        || v.neg != 0
                        || v.opsel != 0
                        || v.omod != 0
                        || v.clamp
                    {
                        return None;
                    }
                    let &[(_, dst)] = inst.writes.as_slice() else {
                        return None;
                    };
                    let (a, mut cost) = src(v.src.first()?)?;
                    let form = match name {
                        "v_readfirstlane_b32" => {
                            cost.depth = cost.depth.saturating_add(u8::from(cost.blocked));
                            cost.blocked = false;
                            Wave
                        }
                        "v_mov_b32" => a,
                        "v_bfrev_b32" | "v_not_b32" => {
                            cost.blocked |= name == "v_bfrev_b32";
                            match a {
                                Wave => Wave,
                                Offset(_) | Head => Head,
                                _ => Exact(dst),
                            }
                        }
                        "v_add_nc_u32" | "v_sub_nc_u32" | "v_mul_lo_u32" | "v_lshlrev_b32"
                        | "v_lshrrev_b32" | "v_and_b32" | "v_or_b32" | "v_xor_b32" => {
                            let (b, right) = src(v.src.get(1)?)?;
                            cost.depth = cost.depth.max(right.depth);
                            cost.blocked |= right.blocked;
                            match (a, b) {
                                (Exact(_) | Literal, Exact(_) | Literal) => Exact(dst),
                                (Wave, Wave | Literal) | (Literal, Wave) => Wave,
                                (Exact(x) | Offset(x), Wave)
                                    if matches!(name, "v_add_nc_u32" | "v_sub_nc_u32") =>
                                {
                                    Offset(x)
                                }
                                (Wave, Exact(x) | Offset(x)) if name == "v_add_nc_u32" => Offset(x),
                                _ => Head,
                            }
                        }
                        _ => return None,
                    };
                    facts.insert(dst, (form, cost));
                }
                Fields::Buffer {
                    data: Some(Operand::Vector { reg, dwords: 1 }),
                    addr:
                        Operand::Vector {
                            reg: address,
                            dwords: 1,
                        },
                    offen: true,
                    idxen: false,
                    format: None,
                    ..
                } if name == "buffer_store_dword" && reg != address => {
                    if inst
                        .reads
                        .iter()
                        .any(|(r, x)| *r != Reg::V(*reg) && changed(x))
                    {
                        return None;
                    }
                    let value = inst.read(Reg::V(*reg))?;
                    let &(form, cost) = facts.get(&value)?;
                    // A group UAV fence costs more than a shared-memory fence.
                    // Keep short load chains on the ordinary publication path.
                    if cost.depth < if loads { 4 } else { 2 } {
                        return None;
                    }
                    let base = match form {
                        Wave => None,
                        Offset(x) => Some(x),
                        _ => return None,
                    };
                    output = Some(Self {
                        output: value,
                        base,
                        loads,
                    });
                }
                Fields::Buffer { .. } | Fields::Smem { .. } | Fields::Sop { .. } => {
                    if inst.reads.iter().any(|(_, x)| changed(x)) {
                        return None;
                    }
                    if matches!(inst.fields, Fields::Buffer { .. }) {
                        if name != "buffer_load_dword" {
                            return None;
                        }
                        let &[(Reg::V(_), value)] = inst.writes.as_slice() else {
                            return None;
                        };
                        loads = true;
                        facts.insert(
                            value,
                            (
                                Exact(value),
                                Cost {
                                    depth: 0,
                                    blocked: true,
                                },
                            ),
                        );
                    }
                }
                _ => return None,
            }
        }
        output
    }
}

impl Lower<'_> {
    /// Reconstruct the one observable result before obtaining the store's block.
    pub(super) fn final_word(&mut self) -> Result<Option<V>, Why> {
        let Some(result) = self
            .first_reads
            .as_ref()
            .filter(|f| f.pending)
            .and_then(|f| f.deferred)
        else {
            return Ok(None);
        };
        let local = self.i32_of(result.output)?;
        let Some(base) = result.base else {
            return Ok(Some(self.publish_word(local, result.loads)));
        };
        let base = self.i32_of(base)?;
        let delta = self.s.m.bin(self.cur, Bin::Sub, local, base);
        let shared = self.publish_word(delta, result.loads);
        Ok(Some(self.s.m.bin(self.cur, Bin::Add, base, shared)))
    }
}

/// When first-lane reads are the only wave operations, a thread's flat group index
/// identifies its guest wave. No physical wave number or thread relabelling is needed.
pub(super) struct FirstReads {
    flat: V,
    pub(super) head: V,
    upper_slot: bool,
    deferred: Option<FinalRead>,
    pending: bool,
    pub(super) values: FxHashMap<V, V>,
}

impl FirstReads {
    /// Called only for a single full-EXEC block of complete waves, with no guest LDS,
    /// barriers or other lane operations. A resource lookup can recover a
    /// vector index from a scalar first-lane read. Keep it on the general path.
    pub(super) fn supports(p: &Program, readers: &Readers) -> bool {
        let [block] = p.blocks.as_slice() else {
            return false;
        };
        if !block.phis.is_empty() {
            return false;
        }
        block.insts.iter().all(|inst| {
            if Synthetic::of(&inst.machine).is_some()
                || inst
                    .writes
                    .iter()
                    .any(|&(reg, _)| matches!(reg, Reg::S(n) if n == EXEC || n == EXEC + 1))
            {
                return false;
            }
            match &inst.fields {
                Fields::Valu(v) if inst.name() == "v_readfirstlane_b32" => {
                    let &[(Reg::S(0..=105), out)] = inst.writes.as_slice() else {
                        return false;
                    };
                    matches!(v.src.first(), Some(Operand::Vector { dwords: 1, .. }))
                        && v.sdwa.is_none()
                        && v.abs == 0
                        && v.neg == 0
                        && readers.insts.get(&out).is_none_or(|users| {
                            users
                                .iter()
                                .all(|&(_, i)| matches!(block.insts[i].fields, Fields::Valu(_)))
                        })
                }
                Fields::Valu(_) => !inst.name().contains("lane"),
                Fields::Sop { .. } => inst.name() == "s_mov_b32",
                Fields::Sopp { .. } => inst.name() == "s_endpgm",
                Fields::Smem { .. } => inst.name().starts_with("s_load_dword"),
                Fields::Buffer {
                    lds: false,
                    tfe: false,
                    ..
                } => {
                    inst.name().starts_with("buffer_load_")
                        || inst.name().starts_with("buffer_store_")
                }
                _ => false,
            }
        })
    }

    pub(super) fn new(s: &mut Shader, group: u32, p: &Program) -> Self {
        let flat = s.op(
            s.entry,
            "flattenedThreadIdInGroup.i32",
            Attr::ReadNone,
            s.t.i32,
            96,
            &[],
        );
        let head = if group == 64 {
            s.m.i32(0)
        } else {
            let mask = s.m.i32(!63);
            s.m.bin(s.entry, Bin::And, flat, mask)
        };
        Self {
            flat,
            head,
            upper_slot: false,
            deferred: FinalRead::plan(p),
            pending: false,
            values: FxHashMap::default(),
        }
    }
}

impl Lower<'_> {
    /// Read the guest leader of a full wave64 without asking which physical wave holds it.
    pub(super) fn first_in_group(&mut self, own: V) -> V {
        let first = self.first_reads.as_mut().expect("flat first-lane reads");
        // Keep projecting until a live read really needs communication.
        // Even an opaque instruction contributing to the final base need
        // not occur in a first-lane input.
        if first.pending {
            return own;
        }
        if let Some(answer) = self.s.m.at_first(self.cur, own, &mut first.values) {
            return answer;
        }
        if first.deferred.is_some() {
            first.pending = true;
            return own;
        }
        self.publish_word(own, false)
    }

    fn publish_word(&mut self, own: V, loads: bool) -> V {
        let first = self.first_reads.as_mut().expect("flat first-lane reads");
        // One writer per 64 threads. Even and odd publications have disjoint slots.
        // The barrier publishing the next value also closes all reads of the previous
        // slot before its next write, including across intervening local evaluations.
        let leader = self.s.m.cmp(self.cur, pred::EQ, first.flat, first.head);
        let five = self.s.m.i32(5);
        let pair = self.s.m.bin(self.cur, Bin::LShr, first.head, five);
        let side = self.s.m.i32(u32::from(first.upper_slot));
        first.upper_slot = !first.upper_slot;
        let slot = self.s.m.bin(self.cur, Bin::Or, pair, side);
        let lds = self.s.lds();
        let ptr = self.s.m.element(self.cur, lds, slot);
        let at = self.begin_guarded(Some(leader));
        self.s.m.store(self.cur, ptr, own);
        self.end_guarded(at, &[]);
        // If a chain involved buffer loads, order those reads before the
        // terminal store within the group (DXIL UAVFenceThreadGroup).
        self.group_sync_mode(
            self.cur,
            if loads {
                MEETING_MODE | 4
            } else {
                MEETING_MODE
            },
        );
        let value = self.s.m.load(self.cur, ptr);
        if let Some(first) = &mut self.first_reads {
            first.values.insert(own, value);
            first.values.insert(value, value);
        }
        value
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ir;

    const READ: u32 = 0x7e18_0503; // v_readfirstlane_b32 s12, v3
    const MOVE: u32 = 0x7e06_020c; // v_mov_b32 v3, s12
    const ADDRESS: u32 = 0x340a_0082; // v_lshlrev_b32 v5, 2, v0
    const STORE: [u32; 2] = [0xe070_1000, 0x8002_0305]; // store v3 at v5

    fn plan(body: &[u32], store: [u32; 2]) -> Option<FinalRead> {
        let bytes: Vec<_> = body
            .iter()
            .copied()
            .chain(store)
            .chain([0xbf81_0000])
            .flat_map(u32::to_le_bytes)
            .collect();
        let p = ir::build(&bytes, true, 16).unwrap();
        FinalRead::plan(&p)
    }

    #[test]
    fn only_a_reconstructible_terminal_use_can_defer_the_broadcast() {
        let prefix = [
            ADDRESS,
            0x7e06_7100,
            READ, // s12 = first(reverse(v0))
            0x4a06_000c,
            0x7e06_7103,
            READ,        // s12 = first(reverse(v0 + s12))
            0x7e08_020c, // v_mov_b32 v4, s12
        ];
        let body = |tail: &[u32]| [&prefix[..], tail].concat();
        let wave = body(&[MOVE]);
        assert!(plan(&wave, STORE).unwrap().base.is_none());
        // v0 - v4 is v0 plus a shared dword. v4 - v0 and v0 XOR v4 are not.
        assert!(plan(&body(&[0x4c06_0900]), STORE).unwrap().base.is_some());
        assert!(plan(&body(&[0x4c06_0104]), STORE).is_none());
        assert!(plan(&body(&[0x3a06_0900]), STORE).is_none());
        assert!(plan(&wave, [STORE[0], 0x8002_0303]).is_none()); // v3 also addresses the store
        assert!(plan(&body(&[MOVE, STORE[0], STORE[1]]), STORE).is_none());
    }

    #[test]
    fn only_the_output_dependency_counts_towards_the_exchange_cost() {
        // bfrev(v0) contributes the base, outside both first-lane inputs.
        let no_work = [
            ADDRESS,
            0x7e0c_7100,
            0x7e18_0500, // v6 = reverse(v0), s12 = first(v0)
            0x4a06_000c,
            READ,
            0x4a06_0c0c, // s12 = first(s12 + v0), v3 = s12 + v6
        ];
        assert!(plan(&no_work, STORE).is_none());
        let mut body = vec![ADDRESS, 0x7e06_0300]; // v3 = v0
        for n in 1..=4 {
            // v10 = load(v5), v3 = first(v3 + v10)
            body.extend([0xe030_1000, 0x8002_0a05, 0x4a06_070a, READ, MOVE]);
            assert_eq!(plan(&body, STORE).is_some(), n == 4);
        }
        // A load through the deferred value would observe the wrong lane.
        body.extend([0xe030_1000, 0x8002_0a03]);
        assert!(plan(&body, STORE).is_none());
    }
}
