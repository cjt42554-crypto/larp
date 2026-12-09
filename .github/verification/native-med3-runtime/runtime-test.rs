        #[test]
        fn med3_ieee_follows_sgpr_mode_writes() {
            let one = 1.0f32.to_bits();
            let neg_one = (-1.0f32).to_bits();
            let snan = 0x7F81_2345;
            let neg_snan = 0xFF82_3456;
            // s3 holds the requested bit. Exercise 0 -> 1 -> 0 on the same
            // pipeline, then check that writes of 2 and 3 use only the low bit.
            let samples = [
                ([snan, neg_one, one, 0], neg_one),
                ([snan, neg_one, one, 1], one),
                ([snan, neg_one, one, 0], neg_one),
                ([snan, neg_one, one, 2], neg_one),
                ([snan, neg_one, one, 3], one),
                ([neg_one, one, neg_snan, 0], neg_one),
                ([neg_one, one, neg_snan, 1], 0xFFC2_3456),
            ];
            let inputs = samples.map(|(input, _)| input);
            let [med3, sources] = vop3_med3(0, vgpr(1), vgpr(2), vgpr(3));
            // s_setreg_b32 hwreg(HW_REG_MODE, 9, 1), s3; s_nop 7.
            let write_ieee = 0xB983_0241;
            let wait = 0xBF80_0007;
            let arithmetic = [write_ieee, wait, med3, sources];
            // s_getreg_b32 s6, hwreg(HW_REG_MODE, 9, 1); v_mov_b32 v0, s6.
            let read_ieee = [write_ieee, wait, 0xB906_0241, vop1(0x001, 0, sgpr(6))];

            // These single-thread shaders require no physical wave size.
            for (guest_wave, wave64) in [(32, false), (64, true)] {
                let build = |body: &[u32]| with_float_bits(0, || build_cs_with(body, false, [1, 1, 1], wave64, true));
                run_cases(&build(&arithmetic), &inputs, |backend, input, actual| {
                    let &(_, expected) = samples.iter().find(|(bits, _)| *bits == input).unwrap();
                    assert_eq!(
                        actual, expected,
                        "{backend} guest wave{guest_wave} MED3 inputs {input:08x?}: got {actual:08x}, expected {expected:08x}",
                    );
                });
                run_cases(&build(&read_ieee), &inputs, |backend, input, actual| {
                    assert_eq!(
                        actual, input[3] & 1,
                        "{backend} guest wave{guest_wave} MODE.IEEE read after writing s3={:08x}", input[3],
                    );
                });
            }
        }
