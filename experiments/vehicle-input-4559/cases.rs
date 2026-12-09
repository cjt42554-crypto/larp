// SPDX-License-Identifier: GPL-3.0-or-later

#[derive(Debug, PartialEq)]
struct Sample {
    buttons: u32,
    left_y: f32,
    lt: f32,
    rt: f32,
}

fn sample(cfg: &Bindings, keys: &[KeyState], mb: u32, driving: bool, cinematic: bool, wheel: bool,
          _radio_latched: &mut bool) -> Sample {
    #[cfg(has_radio_latch)]
    let mut buttons = {
        let lb = cfg.buttons.iter().any(|&(vk, bit)| bit == LEFT_SHOULDER && bound_vk_held(keys, mb, vk));
        let radio = any_bound_vk_held(keys, mb, &cfg.radio_vks);
        let active = advance_radio_latch(_radio_latched, driving, wheel, radio, lb);
        eval_buttons(cfg, keys, mb, driving, cinematic, driving && !active, false)
    };
    #[cfg(has_old_wheel_gate)]
    let mut buttons = eval_buttons(cfg, keys, mb, driving, cinematic, wheel, false);
    #[cfg(not(any(has_radio_latch, has_old_wheel_gate)))]
    let mut buttons = eval_buttons(cfg, keys, mb, driving, cinematic, false);

    let on = |vks: &[u8]| f32::from(any_bound_vk_held(keys, mb, vks));
    let mut left_y = on(&cfg.move_up) - on(&cfg.move_down);
    #[cfg(has_seat_trigger)]
    let (mut lt, mut rt) = (
        trigger_for_seat(keys, mb, cfg.left_trigger_vk, MB_RIGHT, 0x02, false, &cfg.flight),
        trigger_for_seat(keys, mb, cfg.right_trigger_vk, MB_LEFT, 0x01, false, &cfg.flight),
    );
    #[cfg(not(has_seat_trigger))]
    let (mut lt, mut rt) = early_triggers(cfg, keys, mb);
    if driving {
        apply_driving_overrides(cfg, keys, mb, wheel, cinematic, &mut buttons, &mut lt, &mut rt, &mut left_y);
    }
    Sample { buttons, left_y, lt, rt }
}

fn profile(profile: Profile) -> Bindings {
    build_bindings(&preset_entries(profile))
}

fn check_key(cfg: &Bindings, vk: u8, driving: bool, cinematic: bool, wheel: bool) -> Sample {
    sample(cfg, &[ks(vk)], 0, driving, cinematic, wheel, &mut false)
}

#[test]
fn both_control_keys_follow_real_classic_and_modern_profiles() {
    let classic = profile(Profile::Classic);
    let modern = profile(Profile::Modern);
    for vk in [0xa2, 0xa3] {
        assert_eq!(check_key(&classic, vk, false, false, false).buttons, B);
        assert_eq!(check_key(&modern, vk, false, false, false).buttons, LEFT_STICK);
        for wheel in [false, true] {
            let normal_classic = check_key(&classic, vk, true, false, wheel);
            let normal_modern = check_key(&modern, vk, true, false, wheel);
            assert_eq!(normal_classic.left_y, -1.0);
            assert_eq!(normal_modern.left_y, -1.0);
            assert_eq!(normal_modern.buttons, 0);
            let cinematic_classic = check_key(&classic, vk, true, true, wheel);
            let cinematic_modern = check_key(&modern, vk, true, true, wheel);
            if cfg!(classic_ctrl_passes) {
                assert_eq!(normal_classic.buttons, B);
                assert_eq!((cinematic_classic.buttons, cinematic_classic.left_y), (B, 0.0));
                assert_eq!((cinematic_modern.buttons, cinematic_modern.left_y), (LEFT_STICK, 0.0));
            } else {
                assert_eq!(normal_classic.buttons, 0);
                assert_eq!((cinematic_classic.buttons, cinematic_classic.left_y), (0, -1.0));
                assert_eq!((cinematic_modern.buttons, cinematic_modern.left_y), (0, -1.0));
            }
        }
    }
}

#[test]
fn action_b_from_default_cancel_and_explicit_rebind() {
    for which in [Profile::Classic, Profile::Modern] {
        let built_in = profile(which);
        for driving in [false, true] {
            for cinematic in [false, true] {
                for wheel in [false, true] {
                    assert_eq!(check_key(&built_in, 0x08, driving, cinematic, wheel).buttons, B);
                }
            }
        }
        let mut entries = preset_entries(which);
        entries.extend(parse_ini_text("B = Y\n"));
        assert_eq!(check_key(&build_bindings(&entries), b'Y', true, false, false).buttons, B);
        entries.extend(parse_ini_text("cancel = none\n"));
        assert_eq!(check_key(&build_bindings(&entries), 0x08, true, false, false).buttons, 0);
    }
    assert_eq!(check_key(&profile(Profile::Modern), b'R', true, false, false).buttons, B);
    assert_eq!(check_key(&profile(Profile::Classic), b'B', true, false, false).buttons, X);
}

#[test]
fn dump_staged_input_states() {
    print!("\nINPUT\tprofile\tstage\tinput\tbuttons\tleft_y\tLT\tRT\n");
    for which in [Profile::Classic, Profile::Modern] {
        let cfg = profile(which);
        #[allow(unused_mut)]
        let mut stages = vec![("foot", false, false, false), ("drive", true, false, false),
                              ("cine", true, true, false), ("wheel", true, false, true)];
        #[cfg(has_hud)]
        stages.push(("driver-shop-open", driving_active(true, vehicle::Seat::Driver, mousehook::HudMenuState::Open), false, false));
        #[cfg(has_hud)]
        stages.push(("driver-hud-unknown", driving_active(true, vehicle::Seat::Driver, mousehook::HudMenuState::Unknown), false, false));
        #[cfg(has_old_hud)]
        stages.push(("driver-shop-open", driving_active(true, vehicle::Seat::Driver, true), false, false));

        for (stage, driving, cine, wheel) in stages {
            for (name, keycodes, mb) in [
                ("LCtrl", &[0xa2][..], 0), ("RCtrl", &[0xa3][..], 0),
                ("LShift", &[0xa0][..], 0), ("RShift", &[0xa1][..], 0),
                ("Backspace", &[0x08][..], 0), ("R", &[b'R'][..], 0), ("B", &[b'B'][..], 0),
                ("W", &[b'W'][..], 0), ("S", &[b'S'][..], 0), ("Space", &[0x20][..], 0),
                ("Q", &[b'Q'][..], 0), ("Tab+Q", &[0x09, b'Q'][..], 0),
                ("LMB+RMB", &[][..], MB_LEFT | MB_RIGHT),
            ] {
                let keys: Vec<_> = keycodes.iter().copied().map(ks).collect();
                let Sample { buttons, left_y, lt, rt } = sample(&cfg, &keys, mb, driving, cine, wheel, &mut false);
                println!("INPUT\t{}\t{stage}\t{name}\t{buttons:#06x}\t{left_y:.2}\t{lt:.2}\t{rt:.2}", which.as_str());
            }
        }
    }
}
