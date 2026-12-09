// SPDX-License-Identifier: GPL-3.0-or-later
//! Local fixture for timing the production emitter's RayQuery range guard.

use std::path::Path;

use super::{Attr, Bin, Cast, Term, emit_ray_valid};
use crate::emit::{HostShader, UserData, shader::Shader};
use crate::native::{HwStage, RootType};

const THREADS: u32 = 128;
const RAYS: u32 = 16;
const STRIDE: u32 = 8;
const ROOT_WORDS: [u32; 12] = [
    0x3f00_0000, // lower endpoint seed (+0.5)
    0x3f00_0800, // upper endpoint seed (slightly above +0.5)
    0x0001_ffff, // actual variations leave the input exponent unchanged
    0x0000_9e37, // odd multiplier for the dispatch index
    0x3f00_0000,
    0x3f80_0000,
    0xc000_0000, // origin
    0x3e80_0000,
    0xbd80_0000,
    0x3f80_0000, // direction
    0,
    0,
];

#[derive(Clone, Copy)]
enum Mode {
    ConstantZero,
    Dynamic,
}

impl Mode {
    fn label(self) -> &'static str {
        match self {
            Self::ConstantZero => "constant-zero",
            Self::Dynamic => "dynamic",
        }
    }

    fn clamp_tmin(self) -> bool {
        matches!(self, Self::Dynamic)
    }
}

fn lower_delta(ray: u32) -> u32 {
    ray * 0x8c91
}

fn upper_delta(ray: u32) -> u32 {
    ray * 0x291d
}

fn lower_sign(ray: u32) -> u32 {
    if ray % 5 == 0 { 1 << 31 } else { 0 }
}

fn upper_sign(ray: u32) -> u32 {
    if ray % 4 == 0 { 1 << 31 } else { 0 }
}

fn wrap_shader(dxil: Vec<u8>) -> HostShader {
    let user_data = (0..ROOT_WORDS.len() as u32)
        .map(|i| UserData {
            index: i,
            slot: 0,
            root: RootType::Constants,
            dword: i,
        })
        .collect();
    HostShader {
        stage: HwStage::Cs,
        dxil,
        user_data,
        samplers: Vec::new(),
        static_samplers: Vec::new(),
        root_cbvs: Vec::new(),
        root_srvs: Vec::new(),
        root_uavs: vec![0],
        root_indexed_views: Vec::new(),
        half_views: Vec::new(),
        half_accesses: 0,
        lds_meetings: [0; 2],
        constant_reads: Vec::new(),
        slot_views: Vec::new(),
    }
}

fn emit_shader(mode: Mode, wave: u32, bitcast_zero: bool) -> HostShader {
    let mut shader = Shader::new(false);
    shader.threads = Some([THREADS, 1, 1]);
    shader.wave_size = Some(wave);
    shader.user_data = ROOT_WORDS.len() as u32;
    let (block, i32t, f32t) = (shader.entry, shader.t.i32, shader.t.f32);
    let (zero, three) = (shader.m.i32(0), shader.m.i32(3));
    let args = shader.user_data_handle();
    let out = shader.root_uav_handle(0);
    let mut args_words = Vec::new();
    for row in 0..ROOT_WORDS.len().div_ceil(4) as u32 {
        let row = shader.m.i32(row);
        let words = shader.op(
            block,
            "cbufferLoadLegacy.i32",
            Attr::ReadOnly,
            shader.t.cbuf_ret,
            59,
            &[args, row],
        );
        for index in 0..4 {
            args_words.push(shader.m.extract(block, words, index));
        }
    }
    let origin =
        std::array::from_fn(|i| shader.m.cast(block, Cast::Bitcast, args_words[i + 4], f32t));
    let direction =
        std::array::from_fn(|i| shader.m.cast(block, Cast::Bitcast, args_words[i + 7], f32t));
    let axis = shader.m.i32(0);
    let lane = shader.op(block, "threadId.i32", Attr::ReadNone, i32t, 93, &[axis]);
    let seed = shader.m.bin(block, Bin::Mul, lane, args_words[3]);
    let high_seed = shader.m.bin(block, Bin::Mul, seed, three);
    let mut valid_count = zero;
    let mut clamped_checksum = zero;
    for i in 0..RAYS {
        let tmin = if mode.clamp_tmin() {
            let delta = shader.m.i32(lower_delta(i));
            let salt = shader.m.bin(block, Bin::Add, seed, delta);
            let salt = shader.m.bin(block, Bin::And, salt, args_words[2]);
            let sign = shader.m.i32(lower_sign(i));
            let bits = shader.m.bin(block, Bin::Xor, args_words[0], sign);
            let bits = shader.m.bin(block, Bin::Xor, bits, salt);
            shader.m.cast(block, Cast::Bitcast, bits, f32t)
        } else if bitcast_zero {
            shader.m.cast(block, Cast::Bitcast, zero, f32t)
        } else {
            // Exactly the compile-time +0 value after folding the bitcast in site_ray.
            shader.m.f32(0)
        };
        let delta = shader.m.i32(upper_delta(i));
        let salt = shader.m.bin(block, Bin::Add, high_seed, delta);
        let salt = shader.m.bin(block, Bin::And, salt, args_words[2]);
        let sign = shader.m.i32(upper_sign(i));
        let bits = shader.m.bin(block, Bin::Xor, args_words[1], sign);
        let bits = shader.m.bin(block, Bin::Xor, bits, salt);
        let tmax = shader.m.cast(block, Cast::Bitcast, bits, f32t);
        let (valid, clamped_tmin) = emit_ray_valid(
            &mut shader,
            block,
            tmin,
            mode.clamp_tmin(),
            tmax,
            origin,
            direction,
        );
        let valid = shader.m.cast(block, Cast::ZExt, valid, i32t);
        let clamped = shader.m.cast(block, Cast::Bitcast, clamped_tmin, i32t);
        valid_count = shader.m.bin(block, Bin::Add, valid_count, valid);
        clamped_checksum = shader.m.bin(block, Bin::Add, clamped_checksum, clamped);
    }
    let stride = shader.m.i32(STRIDE);
    let offset = shader.m.bin(block, Bin::Mul, lane, stride);
    let index = shader.m.undef(i32t);
    let mask_xy = shader.m.i8(3);
    let alignment = shader.m.i32(4);
    shader.op(
        block,
        "rawBufferStore.i32",
        Attr::NoUnwind,
        shader.t.void,
        140,
        &[
            out,
            offset,
            index,
            valid_count,
            clamped_checksum,
            index,
            index,
            mask_xy,
            alignment,
        ],
    );
    shader.m.terminate(block, Term::Ret);
    wrap_shader(shader.finish())
}

fn filename(mode: Mode, wave: u32) -> String {
    format!("wave{wave}-{}.dxil", mode.label())
}

#[test]
#[ignore = "local guard timing fixture"]
fn emit_guard_kernels() {
    let dir = std::env::var_os("RAY_GUARD_EMIT_DIR").expect("RAY_GUARD_EMIT_DIR");
    let dir = Path::new(&dir);
    std::fs::create_dir_all(dir).unwrap();
    let bitcast_zero = std::env::var_os("RAY_GUARD_EMIT_BITCAST_ZERO").is_some();
    for wave in [32, 64] {
        for mode in [Mode::ConstantZero, Mode::Dynamic] {
            let shader = emit_shader(mode, wave, bitcast_zero);
            let file = dir.join(filename(mode, wave));
            std::fs::write(&file, &shader.dxil).unwrap();
            println!(
                "fixture {} bytes={} rays_per_lane={RAYS}",
                file.display(),
                shader.dxil.len()
            );
        }
    }
}

#[cfg(windows)]
#[path = "guard_timing_windows.rs"]
mod windows_runner;
