        #[test]
        fn med3_ieee_result_classes_with_fixed_denorm_mode() {
            let snan = 0x7F81_2345;
            let qnan = f32::NAN.to_bits();
            let inf = f32::INFINITY.to_bits();
            let neg_inf = f32::NEG_INFINITY.to_bits();
            let neg_zero = (-0.0f32).to_bits();
            let one = 1.0f32.to_bits();
            let neg_one = (-1.0f32).to_bits();
            // Raw operands and results for IEEE clear/set, checked on native RDNA2.
            let cases = [
                ([snan, neg_inf, inf], [neg_inf, inf]),
                ([neg_inf, snan, inf], [neg_inf, inf]),
                ([neg_inf, inf, snan], [neg_inf, qnan]),
                ([snan, neg_one, one], [neg_one, one]),
                ([snan, neg_inf, neg_zero], [neg_inf, neg_zero]),
                ([snan, neg_inf, 0], [neg_inf, 0]),
                ([inf, neg_zero, neg_inf], [neg_zero, neg_zero]),
                ([inf, 0, neg_inf], [0, 0]),
                ([snan, one, qnan], [one, qnan]),
            ];
            let [op, sources] = vop3_med3(0, vgpr(1), vgpr(2), vgpr(3));
            for (guest_wave, wave64) in [(32, false), (64, true)] {
                for ieee in [0, 1] {
                    // Set FP_DENORM32=0 and then IEEE, waiting after each register write.
                    let body = [
                        0xBA80_0901, 0, 0xBF80_0007, 0xBA80_0241, ieee, 0xBF80_0007, op, sources,
                    ];
                    let shader = with_float_bits(0, || {
                        build_cs_with(&body, false, [1, 1, 1], wave64, true)
                    });
                    let inputs = cases.map(|([a, b, c], expected)| [a, b, c, expected[ieee as usize]]);
                    run_cases(&shader, &inputs, |backend, [a, b, c, expected], actual| {
                        assert!(
                            bits_match_nan_aware(actual, expected),
                            "{backend} guest wave{guest_wave} IEEE={ieee} \
                             ({a:08x}, {b:08x}, {c:08x}): got {actual:08x}, expected {expected:08x}",
                        );
                    });
                }
            }
        }
