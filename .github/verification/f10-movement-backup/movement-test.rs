    #[test]
    fn a_movement_backup_keeps_the_active_keys() {
        use larp_core::pad::PadControl;

        const CHILD_DIR: &str = "CARGO_TEST_LARP_MOVEMENT_BACKUP_DIR";
        const INPUT: &str = "profile = custom\n\
            move_up = W\nmoveup = Up, Mouse4, Up, Mouse4\n\
            move_down = S\nmovedown = none\n\
            move_left = A, Left\nmoveleft = NotAKey\n\
            move_right = Right, D\n";
        let Some(dir) = std::env::var_os(CHILD_DIR).map(PathBuf::from) else {
            // The live controls store loads once per process.
            let dir = std::env::temp_dir().join(format!("larp-movement-backup-{}", std::process::id()));
            std::fs::create_dir(&dir).unwrap();
            let controls = dir.join("controls.ini");
            std::fs::write(&controls, INPUT).unwrap();
            let name = concat!(module_path!(), "::a_movement_backup_keeps_the_active_keys");
            let test = name.split_once("::").unwrap().1;
            let child = std::process::Command::new(std::env::current_exe().unwrap())
                .args(["--exact", test])
                .env(CHILD_DIR, &dir)
                .env("LARP_CONTROLS_INI", &controls)
                .env("LARP_CONTROLS", "mnk")
                .output();
            std::fs::remove_dir_all(&dir).unwrap();
            let output = child.unwrap();
            let stdout = String::from_utf8_lossy(&output.stdout);
            assert!(output.status.success() && stdout.contains("running 1 test"),
                "{stdout}\n{}", String::from_utf8_lossy(&output.stderr));
            return;
        };

        let controls = dir.join("controls.ini");
        assert_eq!(std::fs::read_to_string(&controls).unwrap(), INPUT);
        assert_eq!(mouse::controls_path(), controls);
        let movement = || {
            let keys = mouse::bound_keys();
            [PadControl::LeftStickUp, PadControl::LeftStickDown, PadControl::LeftStickLeft, PadControl::LeftStickRight]
                .map(|control| keys.iter().find(|(c, _)| *c == control).unwrap().1.clone())
        };
        let before = movement();
        assert_eq!(before, [vec![0x26, 0x05], vec![], vec![b'A', 0x25], vec![0x27, b'D']]);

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
        assert_eq!(movement(), before, "restoring the backup changed the movement bindings");

        let saved = std::fs::read_to_string(controls).unwrap();
        let saved = mouse::parse_ini_text(&saved);
        assert_eq!(saved.get("move_up").map(String::as_str), Some("Up, Mouse4"));
        assert_eq!(saved.get("move_down").map(String::as_str), Some("none"));
        assert_eq!(saved.get("move_left").map(String::as_str), Some("A, Left"));
        assert_eq!(saved.get("move_right").map(String::as_str), Some("Right, D"));
    }
