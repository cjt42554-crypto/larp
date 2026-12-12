#[derive(Clone, Copy)]
pub(super) enum Numerator {
    Unsigned,
    RawBits,
    Literal(u32),
}

#[derive(Clone, Copy)]
pub(super) enum GuardCheck {
    None,
    PlainNaN,
    PlainNegativeZero,
}

pub(super) struct Fixture {
    pub(super) name: &'static str,
    pub(super) divisor: u32,
    pub(super) numerator: Numerator,
    pub(super) folds: bool,
    pub(super) cases: &'static [(u32, u32, GuardCheck)],
}

use GuardCheck::{None, PlainNaN, PlainNegativeZero};
use Numerator::{Literal, RawBits, Unsigned};

pub(super) const MARKER_XOR: u32 = 0x4719_FAFE;

pub(super) const FIXTURES: &[Fixture] = &[
    Fixture {
        name: "div255", divisor: 255.0f32.to_bits(), numerator: Unsigned, folds: true,
        cases: &[(0, 0, None), (0, 3, None), (1, 0, None), (1, 1, None), (255, 3, None), (u32::MAX, u32::MAX, None)],
    },
    Fixture {
        name: "overflow", divisor: 1e-35f32.to_bits(), numerator: Unsigned, folds: false,
        cases: &[(0, 1, None), (1, 0, None), (u32::MAX, 0, PlainNaN), (u32::MAX, 1, None)],
    },
    Fixture {
        name: "plus-zero", divisor: 0, numerator: Unsigned, folds: false,
        cases: &[(0, 0, PlainNaN), (0, 1, None), (1, 0, PlainNaN), (1, 1, None)],
    },
    Fixture {
        name: "minus-zero", divisor: 0x8000_0000, numerator: Unsigned, folds: false,
        cases: &[(0, 0, PlainNaN), (0, 1, None), (1, 0, PlainNaN), (1, 1, None)],
    },
    Fixture {
        name: "negative", divisor: (-255.0f32).to_bits(), numerator: Unsigned, folds: false,
        cases: &[(0, 1, PlainNegativeZero), (1, 0, PlainNegativeZero), (1, 1, None), (u32::MAX, 1, None)],
    },
    Fixture {
        name: "below16", divisor: 0x417F_FFFF, numerator: Literal(1.0f32.to_bits()), folds: true,
        cases: &[(0, 0, None), (0, 1, None), (0, 255, None), (0, u32::MAX, None)],
    },
    Fixture {
        name: "above16", divisor: 1.0f32.to_bits(), numerator: Literal(0x4180_0001), folds: true,
        cases: &[(0, 0, None), (0, 1, None), (0, 255, None), (0, u32::MAX, None)],
    },
    Fixture {
        name: "subnormal-quotient", divisor: f32::MAX.to_bits(), numerator: Unsigned, folds: false,
        cases: &[(1, 0, None), (1, u32::MAX, None), (3, u32::MAX, None), (8, u32::MAX, None)],
    },
    Fixture {
        name: "subnormal-divisor", divisor: 1, numerator: Unsigned, folds: false,
        cases: &[(0, 1, None), (1, 0, PlainNaN), (1, 1, None)],
    },
    Fixture {
        name: "raw-float", divisor: 1.0f32.to_bits(), numerator: RawBits, folds: false,
        cases: &[
            (0x8000_0000, 1, PlainNegativeZero), (1, u32::MAX, None),
            (0x007F_FFFF, 2, None), (0x0080_0000, 2, None), (0x807F_FFFF, u32::MAX, None),
            (0x7FC0_0123, 0, PlainNaN), (0x7FC0_0123, 1, None), (0x7F80_0123, 1, None),
        ],
    },
];
