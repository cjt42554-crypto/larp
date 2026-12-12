// Standalone linkage for the archived DSP module.
use std::env;

extern crate self as tracing;

#[macro_export]
macro_rules! info {
    ($message:literal) => {};
}

#[macro_export]
macro_rules! trace {
    ($($field:ident),+, $message:literal) => { let _ = ($($field,)+); };
}

pub use trace as debug;

#[allow(dead_code)]
pub struct HleModule {
    pub name: &'static str,
    pub dlls: &'static [&'static str],
    pub exports: Vec<&'static str>,
}

#[cfg(test)]
macro_rules! assert_layout {
    ($ty:ty, $size:literal, { $($field:ident: $offset:literal,)* }) => {
        assert_eq!(std::mem::size_of::<$ty>(), $size);
        $(assert_eq!(std::mem::offset_of!($ty, $field), $offset);)*
    };
}

#[allow(dead_code)]
mod modules {
    pub mod dsp;

    mod xasync {
        use super::xgameruntime::HRESULT;
        pub const E_INVALIDARG: HRESULT = 0x8007_0057_u32 as i32;
    }

    mod xgameruntime {
        pub type HRESULT = i32;
        pub const S_OK: HRESULT = 0;
    }
}

#[macro_export]
macro_rules! hle_export {
    ($export:ident) => { stringify!($export) };
}

fn main() {
    let args: Vec<_> = env::args().collect();
    match args.as_slice() {
        [_, command] if command == "check" => modules::dsp::check(),
        [_, command, count, stride, iterations] if command == "bench" => {
            assert!(modules::dsp::simd_present(), "benchmark needs x86-64 AVX2 and FMA");
            modules::dsp::bench(
                count.parse().unwrap(),
                stride.parse().unwrap(),
                iterations.parse().unwrap(),
            );
        }
        _ => panic!("usage: dsp-probe check | bench PARTITIONS IR_STRIDE BLOCKS"),
    }
}
