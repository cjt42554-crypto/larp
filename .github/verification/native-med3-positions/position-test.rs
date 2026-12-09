        #[test]
        fn med3_ieee_observes_signaling_nan_order_and_ignores_omod() {
            let snan = 0x7F81_2345;
            let neg_snan = 0xFF82_3456;
            let neg_one = (-1.0f32).to_bits();
            let neg_two = (-2.0f32).to_bits();
            let (zero, quarter, half, one) = (0, 0.25f32.to_bits(), 0.5f32.to_bits(), 1.0f32.to_bits());

            // Raw operands, IEEE-off results [unscaled, mul:2], and the IEEE-on result.
            // Native MED3 quiets a signaling NaN in src2 while retaining its sign and payload.
            let samples = [
                ([snan, neg_one, one, 0], [neg_one, neg_two], one),
                ([neg_one, snan, one, 0], [neg_one, neg_two], one),
                ([neg_one, one, snan, 0], [neg_one, neg_two], 0x7FC1_2345),
                ([neg_snan, neg_one, one, 0], [neg_one, neg_two], one),
                ([neg_one, neg_snan, one, 0], [neg_one, neg_two], one),
                ([neg_one, one, neg_snan, 0], [neg_one, neg_two], 0xFFC2_3456),
                ([neg_one, quarter, one, 0], [quarter, half], quarter),
                ([neg_one, zero, one, 0], [zero, zero], zero),
            ];
            let inputs = samples.map(|(input, _, _)| input);
            let [op, sources] = vop3_med3(0, vgpr(1), vgpr(2), vgpr(3));
            // The single-thread shader has no wave operations. Both guest wave sizes
            // can use the normal arithmetic path on any SM 6.6 device, including WARP.
            for (guest_wave, wave64) in [(32, false), (64, true)] {
                for (scale, omod) in [0, 1 << 27].into_iter().enumerate() {
                    for ieee in [0, 1] {
                        // s_setreg_imm32_b32 hwreg(HW_REG_MODE, 9, 1), ieee; s_nop 7; v_med3_f32.
                        let body = [0xBA80_0241, ieee, 0xBF80_0007, op, sources | omod];
                        let shader = with_float_bits(0, || build_cs_with(&body, false, [1, 1, 1], wave64, true));
                        run_cases(&shader, &inputs, |backend, input, actual| {
                            let &(_, off, on) = samples.iter().find(|(bits, _, _)| *bits == input).unwrap();
                            let expected = if ieee == 0 { off[scale] } else { on };
                            assert_eq!(
                                actual, expected,
                                "{backend} guest wave{guest_wave} MODE.IEEE={ieee} scale={} inputs {input:08x?}: got {actual:08x}, expected {expected:08x}",
                                1 << scale,
                            );
                        });
                    }
                }
            }
        }
