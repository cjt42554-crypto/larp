    #[test]
    #[ignore = "multidimensional first-lane readback on an explicit D3D12 adapter"]
    fn firstlane_dimension_probe() {
        let _one = super::super::host::GPU_TEST_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let widths = std::env::var("SELECT_WIDTHS").expect("guest and host widths");
        let directory = std::env::var_os("SELECT_DUMP").map(std::path::PathBuf::from);
        let emission = std::env::var_os("SELECT_EMIT_ONLY").is_some();
        let host = if emission { None } else { Some(device(false).expect("physical D3D12 adapter")) };
        let codes = |shape: [u32; 3], name: &str| -> &'static [u32] { match (shape, name) {
            // TEST_WORDS
            _ => panic!("unknown multidimensional fixture"),
        }};
        let mut failures = Vec::new();
        for pair in widths.split(',') {
            let pair = pair.parse::<u32>().expect("numeric guest and host widths");
            let (guest, host_wave) = (pair / 100, pair % 100);
            assert!(matches!(guest, 32 | 64) && matches!(host_wave, 32 | 64));
            for [x, y, z] in [[8, 8, 1], [16, 8, 1], [4, 8, 4]] {
                let groupsize = x * y * z;
                for name in ["uniform", "varying"] {
                    let tag = format!("{name}-{pair}-{x}x{y}x{z}");
                    let shader = {
                        struct Reset(Option<bool>);
                        impl Drop for Reset {
                            fn drop(&mut self) {
                                lower::TEST_HOST_WAVE32.set(self.0);
                            }
                        }
                        let _guard = Reset(lower::TEST_HOST_WAVE32.replace(Some(host_wave == 32)));
                        build_firstlane_dimension_cs(codes([x, y, z], name), [x, y, z], guest == 64)
                    };
                    let c = crate::dxbc::Container::parse(&shader.dxil).expect("DXIL container");
                    let data = c.part(crate::dxbc::FourCC::PSV0).expect("pipeline validation data").data;
                    let u32_at = |offset| crate::dxbc::u32_at(data, offset).expect("runtime info v2 field");
                    let (lo, hi) = (u32_at(20), u32_at(24));
                    let dispatch = [u32_at(40), u32_at(44), u32_at(48)];
                    eprintln!("DIM_PROGRAM\t{tag}\t{lo}\t{hi}\t{dispatch:?}\t{}", shader.dxil.len());
                    if name == "uniform" && ((lo, hi) != (0, u32::MAX) || dispatch != [x, y, z]) {
                        failures.push(format!("{tag}: uniform wave bound {lo}..{hi} and group {dispatch:?}"));
                    }
                    if let Some(ref directory) = directory {
                        let path = directory.join(format!("{tag}.dxil"));
                        assert!(!path.exists(), "fixture output already exists");
                        std::fs::write(path, &shader.dxil).expect("write fixture DXIL");
                    }
                    let Some(host) = &host else { continue };
                    for seed in [0x1357_0000u32, 0xeace_0000] {
                        let got = run_words(host, &shader, [seed, 0, 0, 0], groupsize as usize)
                            .expect("one multidimensional workgroup");
                        assert_eq!(got.len(), groupsize as usize);
                        let encoded = got.iter().map(|word| format!("{word:08x}")).collect::<String>();
                        eprintln!("DIM_WORDS\t{tag}\t{seed:08x}\t{encoded}");
                        let mut first = None;
                        let mut mismatches = 0;
                        for (i, actual) in (0..groupsize).zip(got) {
                            let base = if name == "varying" { i - i % guest } else { 0 };
                            let expected = seed.wrapping_add(base << 8).wrapping_add(i);
                            if actual != expected {
                                mismatches += 1;
                                first.get_or_insert((i, actual, expected));
                            }
                        }
                        eprintln!("DIM_READ\t{tag}\t{seed:08x}\t{groupsize}\t{mismatches}");
                        if let Some((i, actual, expected)) = first {
                            failures.push(format!("{tag}: seed {seed:08x} word {i} got {actual:08x}, expected {expected:08x}"));
                        }
                    }
                }
            }
        }
        assert!(failures.is_empty(), "{}", failures.join("\n"));
    }
