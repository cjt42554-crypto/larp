    /// Exercise a single synthetic warm entry, with a fixed simulated on-disk blob.
    #[test]
    fn compare_runtime_knobs_with_one_warm_entry() {
        fn id(vars: &[(&str, &str)]) -> [u8; IDENTITY] {
            let mut p = parts();
            p.env = blob_env(vars.iter().map(|(key,value)| {
                (OsString::from(*key), OsString::from(*value))
            }));
            p.identity()
        }
        let key = [7_u8; 16];
        let blob = [8_u8; 16];
        let blank = id(&[]);
        let record = encode(&blank, vec![__ROW__]);
        let eligible = |identity: &[u8; IDENTITY]| -> bool {
            let Some(entries) = decode(&record, identity) else { return false; };
            entries.get(&key) == Some(&__VALUE__)
        };
        assert!(eligible(&blank));
        assert!(!eligible(&id(&[("LARP_UNCLASSIFIED_CONTROL", "1")])));
        let mut changed = parts();
        changed.env.clear();
        changed.translation[0] ^= 1;
        assert!(!eligible(&changed.identity()));
        assert_eq!(warm_decision(Mode::On, true, true, true), Warm::Skip);
        assert_eq!(warm_decision(Mode::On, true, true, false), Warm::Normal);
        assert_eq!(warm_decision(Mode::On, false, true, true), Warm::Normal);
        assert_eq!(warm_decision(Mode::Off, true, true, true), Warm::Normal);
        assert_eq!(warm_decision(Mode::Verify, true, true, true), Warm::Verify);
        let switches = [
            ("LARP_ALIAS_SHARE", "0", "1"),
            ("LARP_ARENA_KEEP", "0", "1"),
            ("LARP_FG_MIDFRAME", "0", "1"),
            ("LARP_KEPT_MIPS_MB", "64", "128"),
            ("LARP_PRELOAD", "0", "1"),
            ("LARP_LOG_EXAMPLE", "a", "b"),
            ("LARP_DATA_DIR", "first", "second"),
            ("LARP_ALIAS_SHARE_EXTRA", "0", "1"),
            ("LARP_ARENA_KEEP_EXTRA", "0", "1"),
            ("LARP_FG_MIDFRAME_EXTRA", "0", "1"),
            ("LARP_KEPT_MIPS_MB_EXTRA", "64", "128"),
            ("LARP_UNCLASSIFIED_CONTROL", "0", "1"),
            ("VKD3D_CONFIG", "a", "b"),
        ];
        for (name, left, right) in switches {
            for spelled in [name.to_owned(), name.to_ascii_lowercase(), name.replacen("LARP", "LaRp", 1).replacen("VKD3D", "VkD3D", 1)] {
                let k = spelled.as_str();
                let first = id(&[(k, left)]);
                let second = id(&[(k, right)]);
                let x = id(&[(k, left), ("LARP_UNCLASSIFIED_ANCHOR", "a")]);
                let y = id(&[("LARP_UNCLASSIFIED_ANCHOR", "a"), (k, left)]);
                assert_eq!(x, y);
                let retained = eligible(&second);
                let flipped = first == second;
                assert_eq!(retained, second == blank);
                assert_eq!(retained, flipped);
                let first_record = encode(&first, vec![__ROW__]);
                assert_eq!(decode(&first_record, &second).is_some(), flipped);
                let action = warm_decision(Mode::On, true, retained, true);
                let expected = if retained {Warm::Skip} else {Warm::Normal};
                assert_eq!(action, expected);
                let unknown = id(&[(k, right), ("LARP_UNCLASSIFIED_ANCHOR", "b")]);
                assert_ne!(unknown, second);
                assert_ne!(unknown, x);
                println!("\nROW\t{k}\t{retained}\t{flipped}\t{action:?}");
            }
        }
    }
