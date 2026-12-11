    #[test]
    fn fused_half_multiply_add_rounds_once() {
        use super::half_fma_reference::{Rounding, fma};

        // Different inputs for the two packed lanes. Each pair is also run
        // with the lanes swapped so every triple exercises each position.
        let cases = [
            ([0x3e00, 0x3c01, 0x8001], [0x3802, 0x4100, 0x0001]),
            ([0xbe00, 0x3c01, 0x0001], [0x2014, 0x2bd9, 0x3c00]),
            ([0x4450, 0x40e0, 0x8002], [0x0001, 0x3800, 0x0001]),
            ([0x3e00, 0x3c01, 0x0000], [0x7bff, 0x3c01, 0x0000]),
            ([0x8000, 0x3c00, 0x8000], [0x7c00, 0xbc00, 0x0000]),
            ([0x3c00, 0x3c00, 0x8001], [0x0001, 0x0001, 0xbc00]),
            ([0x3c00, 0x3c00, 0x0000], [0x3c00, 0x3c00, 0xbc00]),
            ([0x7c00, 0x3c00, 0xfc00], [0x7c00, 0x0000, 0x3c00]),
            // A subnormal in each source position independently. The results
            // are normal, so zeroing a source cannot hide in result underflow.
            ([0x0001, 0x7800, 0x3c00], [0x7800, 0x8001, 0xbc00]),
            ([0x0400, 0x3c00, 0x0001], [0x8400, 0x3c00, 0x8001]),
            // Normal inputs producing positive/negative subnormal outputs.
            ([0x0400, 0x1400, 0x0000], [0x8400, 0x1400, 0x8000]),
            ([0x0400, 0x1000, 0x0000], [0x8400, 0x1000, 0x0000]),
            ([0x03ff, 0x3c00, 0x0001], [0x83ff, 0x3c00, 0x8001]),
            ([0x7bff, 0x3c00, 0x4bff], [0xfbff, 0x3c00, 0xcc00]),
            // Include all NaN source slots and distinguish scalar preservation
            // of the exact high half from NaN comparison of arithmetic outputs.
            ([0x7c01, 0x3c00, 0x7e00], [0x3c00, 0xfe55, 0x3c00]),
            ([0x3c00, 0x3c00, 0xfc01], [0x8000, 0xfc00, 0x8000]),
        ];

        let sources = u32::from(vgpr(1)) | (u32::from(vgpr(2)) << 9) | (u32::from(vgpr(3)) << 18);
        let scalar = [(0x35 << 26) | (0x34b << 16), sources];
        let accumulate = [(0x36 << 25) | (2 << 9) | u32::from(vgpr(1))];
        // op_sel_hi selects the upper half of all three packed operands.
        let packed = [(0x33 << 26) | (0x0e << 16) | (1 << 14), sources | (3 << 27)];
        for rounding in [Rounding::NearestEven, Rounding::TowardZero] {
            let inputs: Vec<_> = cases
                .iter()
                .flat_map(|&(lo, hi)| {
                    let pack = |lo, hi| u32::from(lo) | (u32::from(hi) << 16);
                    let pair = [
                        pack(lo[0], hi[0]),
                        pack(lo[1], hi[1]),
                        pack(lo[2], hi[2]),
                        pack(fma(lo, rounding), fma(hi, rounding)),
                    ];
                    [pair, pair.map(|v| v.rotate_left(16))]
                })
                .collect();
            for wave64 in [false, true] {
                for (name, op, both) in [
                    ("v_fma_f16", scalar.as_slice(), false),
                    ("v_fmac_f16", accumulate.as_slice(), false),
                    ("v_pk_fma_f16", packed.as_slice(), true),
                ] {
                    // s_round_mode sets MODE[3:2]; half input/output denormals
                    // use the default preservation mode. v0 is the accumulator.
                    let mut body =
                        vec![0xbfa4_0000 | ((rounding as u32) << 2), vop1(1, 0, vgpr(3))];
                    body.extend_from_slice(op);
                    let shader = build_cs_with(&body, false, [1, 1, 1], wave64, false);
                    run_cases(&shader, &inputs, |backend, [a, b, c, expected], got| {
                        let compare = |actual: u16, expected: u16| {
                            actual == expected || (expected == 0x7e00 && actual & 0x7e00 == 0x7e00)
                        };
                        let low = compare(got as u16, expected as u16);
                        let high = if both {
                            compare((got >> 16) as u16, (expected >> 16) as u16)
                        } else {
                            got >> 16 == c >> 16
                        };
                        let expected = if both {
                            expected
                        } else {
                            (c & 0xffff_0000) | (expected & 0xffff)
                        };
                        assert!(
                            low && high,
                            "{backend} {name} wave64={wave64} {rounding:?} {a:08x} * {b:08x} + {c:08x}: {got:08x}, expected {expected:08x}"
                        );
                    });
                }
            }
        }
    }
