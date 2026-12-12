use std::hint::black_box;

/// Represent a finite binary32 value exactly as an integer times a power of two.
fn dyadic(x: f32) -> (i128, i32) {
    let bits = x.to_bits();
    let exponent = (bits >> 23) & 255;
    assert!(exponent < 255);
    let mantissa = bits & 0x7f_ffff;
    let (mantissa, power) = if exponent == 0 {
        (mantissa, -149)
    } else {
        (0x80_0000 | mantissa, exponent as i32 - 150)
    };
    let mantissa = i128::from(mantissa);
    (if bits >> 31 == 0 { mantissa } else { -mantissa }, power)
}

/// Round a positive normal binary32 value specified as an exact rational.
fn round_rational(mut n: u128, mut d: u128) -> u32 {
    if n == 0 {
        return 0;
    }
    let mut power = n.ilog2() as i32 - d.ilog2() as i32;
    let below = if power >= 0 {
        n < d << power
    } else {
        n << -power < d
    };
    if below {
        power -= 1;
    }
    let shift = 23 - power;
    if shift >= 0 {
        n <<= shift;
    } else {
        d <<= -shift;
    }
    assert!((-126..=127).contains(&power));
    let floor = n / d;
    assert!((1 << 23..1 << 24).contains(&floor));
    let twice_remainder = 2 * (n % d);
    let round_up = twice_remainder > d || (twice_remainder == d && floor & 1 == 1);
    let significand = floor as u32 + u32::from(round_up);
    (((power + 127) as u32) << 23) + significand - (1 << 23)
}

/// Exact fused product plus addend, rounded once. This fixture uses an
/// integer first factor (a normalized buffer code) and a positive result.
fn exact_fma(code: u32, hi: f32, low_product: f32) -> (u32, u32) {
    let (hi_m, hi_p) = dyadic(hi);
    let (lo_m, lo_p) = dyadic(low_product);
    let power = if lo_m == 0 { hi_p } else { hi_p.min(lo_p) };
    let mut sum = (i128::from(code) * hi_m) << (hi_p - power);
    if lo_m != 0 {
        sum += lo_m << (lo_p - power);
    }
    let sum = u128::try_from(sum).unwrap();
    let precision = if sum == 0 {
        0
    } else {
        128 - sum.leading_zeros() - sum.trailing_zeros()
    };
    let bits = if power >= 0 {
        round_rational(sum << power, 1)
    } else {
        round_rational(sum, 1u128 << -power)
    };
    (bits, precision)
}

#[inline(never)]
#[unsafe(no_mangle)]
fn std_fma(a: f32, b: f32, c: f32) -> f32 {
    a.mul_add(b, c)
}

#[inline(never)]
#[unsafe(no_mangle)]
fn split(a: f32, b: f32, c: f32) -> f32 {
    black_box(a * b) + c
}

fn widened(a: f32, b: f32, c: f32) -> f32 {
    (f64::from(a) * f64::from(b) + f64::from(c)) as f32
}

fn main() {
    let mut counts = [0; 5];
    let mut max_precision = 0;
    let mut by_width = [[0; 6]; 16];
    for w in 1..=16 {
        let d = (1 << w) - 1;
        let inv = 1.0f64 / f64::from(black_box(d));
        let hi = inv as f32;
        let lo = (inv - f64::from(hi)) as f32;
        for code in 0..d {
            let a = black_box(code) as f32;
            let p_lo = a * lo;
            let want = round_rational(u128::from(code), u128::from(d));
            let (reference, precision) = exact_fma(code, hi, p_lo);
            let host = std_fma(a, hi, p_lo).to_bits();
            let wide = widened(a, hi, p_lo).to_bits();
            let unfused = split(a, hi, p_lo).to_bits();
            let measurements = [
                reference != want,
                wide != reference,
                host != reference,
                unfused != reference,
                host != unfused,
            ];
            let row = &mut by_width[w - 1];
            row[0] += 1;
            for (i, mismatch) in measurements.into_iter().enumerate() {
                row[i + 1] += usize::from(mismatch);
                counts[i] += usize::from(mismatch);
            }
            max_precision = max_precision.max(precision);
            if w == 3 && code == 3 {
                println!(
                    "w3_a3 hi={:08x} lo={:08x} p_lo={:08x} exact={reference:08x} ratio={want:08x} mul_add={host:08x} f64={wide:08x} unfused={unfused:08x}",
                    hi.to_bits(),
                    lo.to_bits(),
                    p_lo.to_bits()
                );
            }
        }
    }
    println!(
        "width\tcases\toracle_vs_ratio\tf64_vs_oracle\tmul_add_vs_oracle\tunfused_vs_oracle\tmul_add_vs_unfused"
    );
    for (w, [cases, oracle, widened, mul_add, unfused, difference]) in
        by_width.into_iter().enumerate()
    {
        println!(
            "{}\t{cases}\t{oracle}\t{widened}\t{mul_add}\t{unfused}\t{difference}",
            w + 1
        );
    }
    println!(
        "totals\t{}\t{}\t{}\t{}\t{}\t{}",
        (1u32 << 17) - 2 - 16,
        counts[0],
        counts[1],
        counts[2],
        counts[3],
        counts[4]
    );
    println!("max_exact_fma_significand_bits={max_precision}");
    assert_eq!(counts[0], 0);
    assert_eq!(counts[1], 0);
}
