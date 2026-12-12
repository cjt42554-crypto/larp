//! Full-EXEC first-lane broadcasts in complete wave64 compute groups.
//! This path uses logical group coordinates. Physical host lane order is immaterial.

use super::super::sites::Synthetic;
use super::{
    Attr, Bin, EXEC, Fields, FxHashMap, Lower, Operand, Program, Readers, Reg, Shader, V, pred,
};

/// When first-lane reads are the only wave operations, a thread's flat group index
/// identifies its guest wave. No physical wave number or thread relabelling is needed.
pub(super) struct FirstReads {
    flat: V,
    pub(super) head: V,
    upper_slot: bool,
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

    pub(super) fn new(s: &mut Shader, group: u32) -> Self {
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
            values: FxHashMap::default(),
        }
    }
}

impl Lower<'_> {
    /// Read the guest leader of a full wave64 without asking which physical wave holds it.
    pub(super) fn first_in_group(&mut self, own: V) -> V {
        let first = self.first_reads.as_mut().expect("flat first-lane reads");
        if let Some(answer) = self.s.m.at_first(self.cur, own, &mut first.values) {
            return answer;
        }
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
        self.group_sync(self.cur);
        let value = self.s.m.load(self.cur, ptr);
        if let Some(first) = &mut self.first_reads {
            first.values.insert(own, value);
            first.values.insert(value, value);
        }
        value
    }
}
