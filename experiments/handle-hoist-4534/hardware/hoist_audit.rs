//! CPU-only fixtures using the production DXIL module and container writer.
use std::{env, fs, hint::black_box, path::PathBuf, time::Instant};

use super::{
    bitcode::{Attr, Bin, Term, Ty, V, pred},
    shader::Shader,
};

struct Kernel {
    s: Shader,
    read_ty: Ty,
    output: V,
    uniforms: V,
    thread: V,
    group: V,
}

impl Kernel {
    fn new(wave: u32) -> Self {
        let mut s = Shader::new(false);
        s.threads = Some([wave, 1, 1]);
        s.wave_size = Some(wave);
        let t = s.t.i32;
        let read_ty = s.m.named_struct("dx.types.ResRet.i32", vec![t; 5]);
        let output = s.root_uav_handle(0);
        let uniforms = s.root_cbv_handle(1);
        let x = s.m.i32(0);
        let thread = s.op(s.entry, "threadIdInGroup.i32", Attr::ReadNone, t, 95, &[x]);
        let group = s.op(s.entry, "groupId.i32", Attr::ReadNone, t, 94, &[x]);
        Self {
            s,
            read_ty,
            output,
            uniforms,
            thread,
            group,
        }
    }

    fn int(&mut self, block: usize, op: Bin, a: V, k: u32) -> V {
        let k = self.s.m.i32(k);
        self.s.m.bin(block, op, a, k)
    }

    fn uniform_slot(&mut self, block: usize) -> V {
        let row = self.s.m.i32(0);
        let returned = self.s.op(
            block,
            "cbufferLoadLegacy.i32",
            Attr::ReadOnly,
            self.s.t.cbuf_ret,
            59,
            &[self.uniforms, row],
        );
        let base = self.s.m.extract(block, returned, 0);
        self.int(block, Bin::And, base, 3)
    }

    fn data_view(&mut self, block: usize, index: V, divergent: bool) -> V {
        self.s.heap_handle(block, index, false, divergent, (11, 0))
    }

    fn load(&mut self, block: usize, view: V, offset: V) -> V {
        let undef = self.s.m.undef(self.s.t.i32);
        let mask = self.s.m.i8(1);
        let align = self.s.m.i32(4);
        let value = self.s.op(
            block,
            "rawBufferLoad.i32",
            Attr::ReadOnly,
            self.read_ty,
            139,
            &[view, offset, undef, mask, align],
        );
        self.s.m.extract(block, value, 0)
    }

    fn store(&mut self, block: usize, offset: V, value: V) {
        let undef = self.s.m.undef(self.s.t.i32);
        let mask = self.s.m.i8(1);
        let align = self.s.m.i32(4);
        self.s.op(
            block,
            "rawBufferStore.i32",
            Attr::NoUnwind,
            self.s.t.void,
            140,
            &[
                self.output,
                offset,
                undef,
                value,
                undef,
                undef,
                undef,
                mask,
                align,
            ],
        );
    }

    fn diamond(mut self, divergent: bool, taps: u32) -> Vec<u8> {
        let entry = self.s.entry;
        let even = self.s.m.new_block();
        let odd = self.s.m.new_block();
        let join = self.s.m.new_block();
        let parity = self.int(entry, Bin::And, self.thread, 1);
        let zero = self.s.m.i32(0);
        let is_even = self.s.m.cmp(entry, pred::EQ, parity, zero);
        let lane_slot = self.int(entry, Bin::And, self.thread, 3);
        let out_offset = self.int(entry, Bin::Mul, self.thread, 4);
        self.s.m.terminate(entry, Term::CondBr(is_even, even, odd));
        for (block, tile) in [(even, 0), (odd, 4)] {
            let index = if divergent {
                lane_slot
            } else {
                self.uniform_slot(block)
            };
            let view = self.data_view(block, index, divergent);
            let mut total = zero;
            for tap in 0..taps {
                let offset = self.int(block, Bin::Add, out_offset, (tap * 8) + tile);
                let value = self.load(block, view, offset);
                total = self.s.m.bin(block, Bin::Add, total, value);
            }
            self.store(block, out_offset, total);
            self.s.m.terminate(block, Term::Br(join));
        }
        self.s.m.terminate(join, Term::Ret);
        self.s.finish()
    }

    fn counted(mut self, mixed: bool, taps: u32) -> Vec<u8> {
        let entry = self.s.entry;
        let header = self.s.m.new_block();
        let body = self.s.m.new_block();
        let exit = self.s.m.new_block();
        let limit = self.int(entry, Bin::And, self.group, 3);
        let lane_slot = self.int(entry, Bin::And, self.thread, 3);
        let thread_start = self.int(entry, Bin::Mul, self.thread, 16);
        let zero = self.s.m.i32(0);
        self.s.m.terminate(entry, Term::Br(header));
        let trip = self.s.m.phi(header, self.s.t.i32);
        let more = self.s.m.cmp(header, pred::IULT, trip, limit);
        self.s.m.terminate(header, Term::CondBr(more, body, exit));
        let static_slot = self.uniform_slot(body);
        let input = self.data_view(body, static_slot, false);
        let row = self.int(body, Bin::Mul, trip, 4);
        let position = self.s.m.bin(body, Bin::Add, row, thread_start);
        let mut total = zero;
        for tap in 0..taps {
            let offset = self.int(body, Bin::Add, position, tap * 4);
            let value = self.load(body, input, offset);
            total = self.s.m.bin(body, Bin::Add, total, value);
        }
        if mixed {
            let lookup_slot = self.int(body, Bin::Add, trip, 4);
            let lookup = self.data_view(body, lookup_slot, false);
            let lane_view = self.data_view(body, lane_slot, true);
            let a = self.load(body, lookup, position);
            let b = self.load(body, lane_view, position);
            total = self.s.m.bin(body, Bin::Add, total, a);
            total = self.s.m.bin(body, Bin::Add, total, b);
        }
        self.store(body, position, total);
        let next = self.int(body, Bin::Add, trip, 1);
        self.s.m.set_phi(trip, vec![(zero, entry), (next, body)]);
        self.s.m.terminate(body, Term::Br(header));
        self.s.m.terminate(exit, Term::Ret);
        self.s.finish()
    }
}

fn shader(case: &str, wave: u32) -> Vec<u8> {
    let kernel = Kernel::new(wave);
    match case {
        "diamond-uniform" => kernel.diamond(false, 1),
        "diamond-nonuniform" => kernel.diamond(true, 1),
        "loop-invariant" => kernel.counted(false, 1),
        "loop-mixed" => kernel.counted(true, 4),
        "tile8" => kernel.diamond(false, 8),
        _ => panic!("unknown fixture {case}"),
    }
}

pub fn capture() {
    let case = env::var("HOIST_AUDIT_CASE").unwrap();
    let wave = env::var("HOIST_AUDIT_WAVE").unwrap().parse().unwrap();
    let path = PathBuf::from(env::var_os("HOIST_AUDIT_OUTPUT").unwrap());
    let repeats: usize = env::var("HOIST_AUDIT_REPEATS").unwrap().parse().unwrap();
    let now = Instant::now();
    let bytes = shader(&case, wave);
    let first = now.elapsed().as_nanos();
    let now = Instant::now();
    for _ in 0..repeats {
        black_box(shader(black_box(&case), black_box(wave)));
    }
    let warmed = now.elapsed().as_nanos();
    println!(
        "hoist_audit\t{case}\t{wave}\t{first}\t{repeats}\t{warmed}\t{}",
        bytes.len()
    );
    fs::write(path, bytes).unwrap();
}
