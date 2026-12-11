mod half_fma_reference {
    const SIGN: u16 = 0x8000;
    const INF: u16 = 0x7c00;
    const NAN: u16 = 0x7e00;

    #[derive(Clone, Copy, Debug)]
    pub(super) enum Rounding {
        NearestEven = 0,
        TowardZero = 3,
    }

    // The absolute value of a finite half in units of 2^-24.
    // INF serves only as a virtual 65536 neighbour when rounding a finite sum.
    fn units(bits: u16) -> u128 {
        let exponent = u32::from(bits >> 10);
        let fraction = u128::from(bits & 0x3ff);
        if exponent == 0 {
            fraction
        } else {
            (1024 + fraction) << (exponent - 1)
        }
    }

    pub(super) fn fma([a, b, c]: [u16; 3], rounding: Rounding) -> u16 {
        let [abs_a, abs_b, abs_c] = [a, b, c].map(|bits| bits & !SIGN);
        let product_sign = (a ^ b) & SIGN;
        if [abs_a, abs_b, abs_c].into_iter().any(|bits| bits > INF) {
            return NAN;
        }
        if abs_a == INF || abs_b == INF {
            if abs_a == 0 || abs_b == 0 || (abs_c == INF && product_sign != c & SIGN) {
                return NAN;
            }
            return product_sign | INF;
        }
        if abs_c == INF {
            return c;
        }

        // A binary16 product and its addend fit exactly in i128 at scale 2^-48.
        let signed = |magnitude: u128, sign: u16| {
            let magnitude = magnitude as i128;
            if sign == 0 { magnitude } else { -magnitude }
        };
        let sum = signed(units(abs_a) * units(abs_b), product_sign)
            + signed(units(abs_c) << 24, c & SIGN);
        if sum == 0 {
            return product_sign & c;
        }
        let sign = if sum < 0 { SIGN } else { 0 };
        let magnitude = sum.unsigned_abs();

        // Positive half encodings form a monotonic grid. Find its two neighbours,
        // then compare against the exact midpoint (65520 at the overflow edge).
        let (mut lower, mut upper) = (0, INF);
        while upper - lower > 1 {
            let mid = lower + (upper - lower) / 2;
            if units(mid) << 24 <= magnitude {
                lower = mid;
            } else {
                upper = mid;
            }
        }
        let midpoint_twice = (units(lower) + units(upper)) << 24;
        let round_up = matches!(rounding, Rounding::NearestEven)
            && (2 * magnitude > midpoint_twice
                || (2 * magnitude == midpoint_twice && lower & 1 != 0));
        sign | if round_up { upper } else { lower }
    }

    #[test]
    fn reference_resolves_binary16_ties_on_the_exact_grid() {
        use Rounding::{NearestEven, TowardZero};

        // Exact midpoint between zero and the first subnormal, and either side
        // of the boundary at which a finite product rounds to infinity.
        assert_eq!(fma([0x8400, 0x1000, 0], NearestEven), 0x8000);
        assert_eq!(fma([0x7bff, 0x3c00, 0x4bff], NearestEven), 0x7bff);
        assert_eq!(fma([0x7bff, 0x3c00, 0x4c00], NearestEven), 0x7c00);
        assert_eq!(fma([0x7bff, 0x3c00, 0x4c00], TowardZero), 0x7bff);
    }
}
