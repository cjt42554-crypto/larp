// SPDX-License-Identifier: GPL-3.0-or-later
use std::hint::black_box;

#[inline]
fn baseline(v: f32) -> i16 {
    (v * 32768.0).round().clamp(-32768.0, 32767.0) as i16
}

#[inline]
fn portable(v: f32) -> i16 {
    let s = v * 32768.0;
    (s + f32::from_bits(0x3eff_ffff).copysign(s)) as i16
}

fn main() {
    let started = std::time::Instant::now();
    let mut total = 0_u64;
    for raw in 0..=u32::MAX {
        let value = black_box(f32::from_bits(raw));
        let expected = baseline(value);
        let observed = portable(value);
        if expected != observed {
            panic!("input {raw:08x}: expected {expected}, observed {observed}");
        }
        total += 1;
    }
    assert_eq!(total, 1_u64 << 32);
    println!("{total} binary32 input encodings matched under default rounding in {:.2}s", started.elapsed().as_secs_f64());
}
