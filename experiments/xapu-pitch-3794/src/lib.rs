#![allow(dead_code)]

struct HleModule {
    name: &'static str,
    dlls: &'static [&'static str],
    exports: Vec<(&'static str, usize)>,
}

macro_rules! hle_export {
    ($f:ident) => {
        (stringify!($f), $f as *const () as usize)
    };
}
pub(crate) use hle_export;

macro_rules! assert_layout {
    ($t:ty, $size:expr, { $($field:ident: $offset:expr),* $(,)? }) => {{
        assert_eq!(::core::mem::size_of::<$t>(), $size);
        $(assert_eq!(::core::mem::offset_of!($t, $field), $offset);)*
    }};
}

mod xasync {
    pub const E_INVALIDARG: i32 = 0x8007_0057_u32 as i32;
}
mod xgameruntime {
    pub type HRESULT = i32;
    pub const S_OK: i32 = 0;
}

mod apu;
