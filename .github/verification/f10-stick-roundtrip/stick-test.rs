    #[test]
    fn an_f10_backup_keeps_the_active_stick_keys() {
        use larp_core::pad::PadControl::{self, *};

        const CHILD_DIR: &str = "CARGO_TEST_LARP_MOVEMENT_BACKUP_DIR";
        const CHILD_PHASE: &str = "CARGO_TEST_LARP_STICK_BACKUP_PHASE";
        const INPUT: &str = "profile = custom\n\
            move_up = W\nmoveup = Up, Mouse4, Up, Mouse4\n\
            move_down = S\nmovedown = none\n\
            move_left = A, Left\nmoveleft = NotAKey\n\
            move_right = Right, D\n\
            right_stick_up = I\nrightstickup = F8, Mouse5, F8, Mouse5\n\
            right_stick_down = K\nrightstickdown = unbound\n\
            right_stick_left = J, U\nrightstickleft = NotAKey\n\
            right_stick_right = L, O\n";
        const EXPECTED: [(&str, &str, PadControl, &[u8]); 8] = [
            ("move_up", "Up, Mouse4", LeftStickUp, &[0x26, 0x05]),
            ("move_down", "none", LeftStickDown, &[]),
            ("move_left", "A, Left", LeftStickLeft, &[b'A', 0x25]),
            ("move_right", "Right, D", LeftStickRight, &[0x27, b'D']),
            ("right_stick_up", "F8, Mouse5", RightStickUp, &[0x77, 0x06]),
            ("right_stick_down", "none", RightStickDown, &[]),
            ("right_stick_left", "J, U", RightStickLeft, b"JU"),
            ("right_stick_right", "L, O", RightStickRight, b"LO"),
        ];

        let Some(dir) = std::env::var_os(CHILD_DIR).map(PathBuf::from) else {
            // A fresh process loads the controls store once from the same file.
            let dir = std::env::temp_dir().join(format!("larp-stick-backup-{}", std::process::id()));
            std::fs::create_dir(&dir).unwrap();
            let controls = dir.join("controls.ini");
            std::fs::write(&controls, INPUT).unwrap();
            let name = concat!(module_path!(), "::an_f10_backup_keeps_the_active_stick_keys");
            let test = name.split_once("::").unwrap().1;
            for phase in ["round-trip", "reload"] {
                let output = std::process::Command::new(std::env::current_exe().unwrap())
                    .args(["--exact", test])
                    .env(CHILD_DIR, &dir)
                    .env(CHILD_PHASE, phase)
                    .env("LARP_CONTROLS_INI", &controls)
                    .env("LARP_CONTROLS", "mnk")
                    .output();
                let success = output.as_ref().is_ok_and(|output| {
                    output.status.success() && String::from_utf8_lossy(&output.stdout).contains("running 1 test")
                });
                if !success || phase == "reload" {
                    std::fs::remove_dir_all(&dir).unwrap();
                }
                let output = output.unwrap();
                assert!(
                    success,
                    "{phase}\n{}\n{}",
                    String::from_utf8_lossy(&output.stdout),
                    String::from_utf8_lossy(&output.stderr)
                );
            }
            return;
        };

        let controls = dir.join("controls.ini");
        assert_eq!(mouse::controls_path(), controls);
        let active_keys = || {
            let keys = mouse::bound_keys();
            EXPECTED.map(|(_, _, control, _)| {
                keys.iter().find(|(c, _)| *c == control).unwrap().1.clone()
            })
        };
        let want = EXPECTED.map(|(_, _, _, keys)| keys.to_vec());
        assert_eq!(active_keys(), want);
        if std::env::var(CHILD_PHASE).as_deref() == Ok("reload") {
            return;
        }
        assert_eq!(std::fs::read_to_string(&controls).unwrap(), INPUT);

        let mut s = State {
            path: dir.join("settings.ini"),
            file: super::super::file::File::parse(&super::super::file::default_text()),
            opts: Vec::new(),
            menu: Default::default(),
            manager: None,
            live: false,
            applied: false,
        };
        let entries: Vec<_> = snapshot(&s).into_iter().filter(|e| e.section == CONTROLS_SECTION).collect();
        let backup = export_path(&s);
        save(&backup, &render(&entries)).unwrap();
        import_file(&mut s, &backup);
        assert_eq!(active_keys(), want, "restoring the backup changed the active stick bindings");

        for path in [backup, controls] {
            let saved = mouse::parse_ini_text(&std::fs::read_to_string(path).unwrap());
            for (name, keys, _, _) in EXPECTED {
                assert_eq!(saved.get(name).map(String::as_str), Some(keys));
                assert!(!saved.contains_key(&name.replace('_', "")));
            }
        }
    }
