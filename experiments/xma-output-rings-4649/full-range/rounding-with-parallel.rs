use std::arch::asm;

#[cfg(not(all(target_arch = "x86_64", target_os = "linux")))]
compile_error!("This diagnostic uses the x86-64 Linux calling convention.");

#[link(name = "m")]
unsafe extern "C" {
    fn roundf(value: f32) -> f32;
}

const CONSTANTS: [u32; 8] = [
    32768.0f32.to_bits(), (-32768.0f32).to_bits(), 32767.0f32.to_bits(),
    (-0.0f32).to_bits(), 0x3eff_ffff, 65536.0f32.to_bits(),
    (-1.0f32).to_bits(), 1.0f32.to_bits(),
];

#[derive(Clone, Copy)]
enum CaseKind {
    BelowHalf,
    Half,
    AboveHalf,
    Integer,
    Edge,
}

#[derive(Clone, Copy)]
struct Case {
    bits: u32,
    kind: CaseKind,
}

fn scaled_integer_bits(magnitude: u32, scale_shift: u32) -> u32 {
    if magnitude == 0 {
        return 0;
    }
    let highest = magnitude.ilog2();
    let exponent = highest + 127 - scale_shift;
    let fraction = (magnitude << (23 - highest)) & 0x007f_ffff;
    (exponent << 23) | fraction
}

fn cases() -> Vec<Case> {
    let mut v = Vec::new();
    for sign in [0, 0x8000_0000u32] {
        for n in 0..32768 {
            let half = scaled_integer_bits(2 * n + 1, 16);
            for (bits, kind) in [
                (half - 1, CaseKind::BelowHalf),
                (half, CaseKind::Half),
                (half + 1, CaseKind::AboveHalf),
            ] {
                v.push(Case { bits: sign | bits, kind });
            }
        }
    }
    for sample in i32::from(i16::MIN)..=i32::from(i16::MAX) {
        let sign = if sample < 0 { 0x8000_0000 } else { 0 };
        v.push(Case {
            bits: sign | scaled_integer_bits(sample.unsigned_abs(), 15),
            kind: CaseKind::Integer,
        });
    }
    for sign in [0, 0x8000_0000] {
        for word in [
            0x0000_0000, 0x0000_0001, 0x007f_ffff, 0x0080_0000,
            0x3f7f_ffff, 0x3f80_0000, 0x3f80_0001, 0x7f7f_ffff,
            0x7f80_0000, 0x7f80_0001, 0x7fbf_ffff, 0x7fc0_0000,
            0x7fc0_0123, 0x7fff_ffff,
        ] {
            v.push(Case { bits: sign | word, kind: CaseKind::Edge });
        }
    }
    v
}

// Decode v * 2^15 as an integer mantissa times a power of two. This
// reference never runs a floating-point instruction or uses the q formula.
fn oracle(bits: u32) -> i16 {
    let negative = bits >> 31 != 0;
    let magnitude = bits & 0x7fff_ffff;
    if magnitude > 0x7f80_0000 {
        return 0;
    }
    if magnitude >= 0x3f80_0000 {
        return if negative { i16::MIN } else { i16::MAX };
    }
    let exponent = (magnitude >> 23) as i32;
    let frac = magnitude & 0x007f_ffff;
    let (mantissa, shift) = if exponent == 0 {
        (frac, 134)
    } else {
        (frac | 0x0080_0000, 135 - exponent)
    };
    let rounded = if shift >= 25 {
        0
    } else {
        (mantissa + (1 << (shift - 1))) >> shift
    };
    let signed = if negative { -(rounded as i32) } else { rounded as i32 };
    signed.clamp(i32::from(i16::MIN), i32::from(i16::MAX)) as i16
}

#[inline(never)]
#[unsafe(no_mangle)]
pub extern "C" fn scalar_pcm(v: f32) -> i16 {
    (v * 32768.0).round().clamp(-32768.0, 32767.0) as i16
}

#[target_feature(enable = "avx2")]
#[inline(never)]
#[unsafe(no_mangle)]
pub fn scalar_pcm_avx2(v: f32) -> i16 {
    (v * 32768.0).round().clamp(-32768.0, 32767.0) as i16
}

fn mxcsr() -> u32 {
    let mut saved = 0u32;
    // SAFETY: STMXCSR writes exactly one u32 to the provided writable address.
    unsafe { asm!("stmxcsr [{saved}]", saved = in(reg) &mut saved, options(nostack)) };
    saved
}

#[target_feature(enable = "avx2")]
unsafe fn vector_probe(input: &[u32; 8], mode: u32) -> [[i16; 8]; 4] {
    let (mut half_down, mut nearest_conversion, mut integer, mut parallel) = ([0; 8], [0; 8], [0; 8], [0; 8]);
    let mut saved = 0u32;
    // SAFETY: the caller checked AVX2. All loads and stores name live arrays of
    // the specified size, and MXCSR is restored within the same asm block.
    unsafe {
        asm!(
            "stmxcsr [{saved}]",
            "ldmxcsr [{mode}]",
            "vmovups ymm0, ymmword ptr [{input}]",
            "vbroadcastss ymm1, dword ptr [{k} + 0]",
            "vmulps ymm2, ymm0, ymm1",
            "vbroadcastss ymm3, dword ptr [{k} + 4]",
            "vbroadcastss ymm4, dword ptr [{k} + 8]",
            "vminps ymm5, ymm2, ymm4",
            "vmaxps ymm5, ymm5, ymm3",
            "vbroadcastss ymm6, dword ptr [{k} + 12]",
            "vandps ymm6, ymm5, ymm6",
            "vbroadcastss ymm1, dword ptr [{k} + 16]",
            "vorps ymm6, ymm6, ymm1",
            "vaddps ymm5, ymm5, ymm6",
            "vcmpps ymm7, ymm0, ymm0, 7",
            "vandps ymm5, ymm5, ymm7",
            "vcvttps2dq ymm5, ymm5",
            "vextracti128 xmm6, ymm5, 1",
            "vpackssdw xmm5, xmm5, xmm6",
            "vmovdqu xmmword ptr [{half}], xmm5",
            // The older variant clamps in the opposite order and uses CVTPS2DQ.
            "vmaxps ymm5, ymm2, ymm3",
            "vminps ymm5, ymm5, ymm4",
            "vcvtps2dq ymm5, ymm5",
            "vextracti128 xmm6, ymm5, 1",
            "vpackssdw xmm5, xmm5, xmm6",
            "vmovdqu xmmword ptr [{older}], xmm5",
            // q = trunc(clamp(v, -1, 1) * 65536), with NaN lanes cleared.
            "vbroadcastss ymm3, dword ptr [{k} + 24]",
            "vbroadcastss ymm4, dword ptr [{k} + 28]",
            "vandps ymm5, ymm0, ymm7",
            "vmaxps ymm5, ymm5, ymm3",
            "vminps ymm5, ymm5, ymm4",
            "vbroadcastss ymm1, dword ptr [{k} + 20]",
            "vmulps ymm5, ymm5, ymm1",
            "vcvttps2dq ymm5, ymm5",
            // The parallel-sign variant takes its add mask from an ordered v >= 0.
            "vxorps ymm2, ymm2, ymm2",
            "vcmpps ymm3, ymm0, ymm2, 29",
            "vpsubd ymm4, ymm5, ymm3",
            "vpsrad ymm4, ymm4, 1",
            "vextracti128 xmm6, ymm4, 1",
            "vpackssdw xmm4, xmm4, xmm6",
            "vmovdqu xmmword ptr [{parallel}], xmm4",
            "vpcmpeqd ymm2, ymm2, ymm2",
            "vpcmpgtd ymm3, ymm5, ymm2",
            "vpsubd ymm5, ymm5, ymm3",
            "vpsrad ymm5, ymm5, 1",
            "vextracti128 xmm6, ymm5, 1",
            "vpackssdw xmm5, xmm5, xmm6",
            "vmovdqu xmmword ptr [{integer}], xmm5",
            "ldmxcsr [{saved}]",
            saved = in(reg) &mut saved,
            mode = in(reg) &mode,
            input = in(reg) input.as_ptr(),
            k = in(reg) CONSTANTS.as_ptr(),
            half = in(reg) half_down.as_mut_ptr(),
            older = in(reg) nearest_conversion.as_mut_ptr(),
            integer = in(reg) integer.as_mut_ptr(),
            parallel = in(reg) parallel.as_mut_ptr(),
            out("ymm0") _, out("ymm1") _, out("ymm2") _, out("ymm3") _,
            out("ymm4") _, out("ymm5") _, out("ymm6") _, out("ymm7") _,
            options(nostack),
        );
    }
    [half_down, nearest_conversion, integer, parallel]
}

fn scalar_libm_probe(value: f32, mode: u32) -> i16 {
    let mut saved = 0u32;
    let rounded: f32;
    // SAFETY: roundf uses the System V C ABI and specifies rounding
    // independently of the current direction. r12 preserves the save
    // pointer across the call. The asm block restores MXCSR before Rust.
    unsafe {
        asm!(
            "stmxcsr [r12]",
            "ldmxcsr [{mode}]",
            "mulss xmm0, dword ptr [{scale}]",
            "call {roundf}",
            "ldmxcsr [r12]",
            mode = in(reg) &mode,
            scale = in(reg) CONSTANTS.as_ptr(),
            roundf = sym roundf,
            in("r12") &mut saved,
            inout("xmm0") value => rounded,
            clobber_abi("C"),
        );
    }
    rounded.clamp(-32768.0, 32767.0) as i16
}

#[target_feature(enable = "avx2")]
unsafe fn scalar_inline_probe(value: f32, mode: u32) -> i16 {
    let mut saved = 0u32;
    let rounded: f32;
    // SAFETY: the caller checked AVX2. This replays the scalar rounding
    // instructions inside one asm block and restores MXCSR before Rust.
    unsafe {
        asm!(
            "stmxcsr [{saved}]",
            "ldmxcsr [{mode}]",
            "vmulss xmm0, xmm0, dword ptr [{k} + 0]",
            "vbroadcastss xmm1, dword ptr [{k} + 12]",
            "vandps xmm1, xmm0, xmm1",
            "vbroadcastss xmm2, dword ptr [{k} + 16]",
            "vorps xmm1, xmm2, xmm1",
            "vaddss xmm0, xmm0, xmm1",
            "vroundss xmm0, xmm0, xmm0, 11",
            "ldmxcsr [{saved}]",
            saved = in(reg) &mut saved,
            mode = in(reg) &mode,
            k = in(reg) CONSTANTS.as_ptr(),
            inout("xmm0") value => rounded,
            out("xmm1") _, out("xmm2") _,
            options(nostack),
        );
    }
    rounded.clamp(-32768.0, 32767.0) as i16
}

#[derive(Clone, Copy, Default)]
struct Stats {
    mismatches: [usize; 5],
    first: Option<(u32, i16, i16)>,
}

impl Stats {
    fn compare(&mut self, case: Case, expected: i16, actual: i16) {
        if actual != expected {
            self.mismatches[case.kind as usize] += 1;
            self.first.get_or_insert((case.bits, expected, actual));
        }
    }
}

fn main() {
    assert!(is_x86_feature_detected!("avx2"), "requires AVX2");
    let original = mxcsr();
    assert_eq!(original & 0xe040, 0, "requires the default incoming FP controls");
    let cases = cases();
    let modes = [("nearest", 0), ("down", 1), ("up", 2), ("toward-zero", 3)];
    let names = ["half_down", "cvtps2dq", "count_halves", "parallel_sign", "scalar_libm", "scalar_inline"];
    let mut scalar_default = [Stats::default(); 2];

    eprintln!("cases={} half_adjacent={} integers={} edge={}", cases.len(), 3 * 65536, 65536, 28);
    println!("mode\timplementation\tbelow_half\texact_half\tabove_half\tinteger\tedge\tfirst_bits\texpected\tactual");
    for (name, rc) in modes {
        let mode = (original & !0xe040) | 0x1f80 | (rc << 13);
        let mut stats = [Stats::default(); 6];
        for chunk in cases.chunks(8) {
            let mut words = [0u32; 8];
            for (word, case) in words.iter_mut().zip(chunk) {
                *word = case.bits;
            }
            // SAFETY: AVX2 is available and vector_probe confines RC changes to asm.
            let values = unsafe { vector_probe(&words, mode) };
            for (lane, &case) in chunk.iter().enumerate() {
                let expected = oracle(case.bits);
                let value = f32::from_bits(case.bits);
                for (kind, outputs) in values.iter().enumerate() {
                    stats[kind].compare(case, expected, outputs[lane]);
                }
                stats[4].compare(case, expected, scalar_libm_probe(value, mode));
                // SAFETY: AVX2 is available and the probe restores MXCSR in asm.
                stats[5].compare(case, expected, unsafe { scalar_inline_probe(value, mode) });
                if rc == 0 {
                    scalar_default[0].compare(case, expected, scalar_pcm(value));
                    // SAFETY: AVX2 is available, with the original Rust FP environment.
                    scalar_default[1].compare(case, expected, unsafe { scalar_pcm_avx2(value) });
                }
            }
        }
        for (impl_name, stat) in names.into_iter().zip(stats) {
            let [below, at, above, int, edge] = stat.mismatches;
            if let Some((bits, expected, actual)) = stat.first {
                println!("{name}\t{impl_name}\t{below}\t{at}\t{above}\t{int}\t{edge}\t{bits:08x}\t{expected}\t{actual}");
            } else {
                println!("{name}\t{impl_name}\t{below}\t{at}\t{above}\t{int}\t{edge}\t-\t-\t-");
            }
        }
        assert!(stats[2].first.is_none(), "count-halves differs from oracle");
        assert!(stats[3].first.is_none(), "parallel-sign differs from oracle");
        assert_eq!(mxcsr() & !0x3f, original & !0x3f, "FP control state leaked");
    }
    assert!(scalar_default.iter().all(|stat| stat.first.is_none()));
    eprintln!("Rust scalar and Rust AVX2 scalar both matched the oracle in the default FP environment.");
}
