    #[test]
    #[ignore = "readback of synthetic select masks on an explicit D3D12 adapter"]
    fn scalar_select_probe() {
        let _one = super::super::host::GPU_TEST_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let directory = std::path::PathBuf::from(std::env::var_os("SELECT_DUMP").expect("probe directory"));
        let numbers = |key| std::env::var(key).unwrap().split(',').map(|x| x.parse::<u32>().unwrap()).collect::<Vec<_>>();
        let cases = std::env::var("SELECT_CASES").expect("cases");
        let widths = numbers("SELECT_WIDTHS");
        let sizes = numbers("SELECT_SIZES");
        let emission = std::env::var_os("SELECT_EMIT_ONLY").is_some();
        let host = (!emission).then(|| device(false).expect("physical D3D12 adapter"));
        let codes = |wave, name| -> &'static [u32] { match (wave, name) {
            // TEST_WORDS
            _ => panic!("unknown case"),
        }};
        for &pair in &widths {
            let (guest_width, host_width) = (pair / 100, pair % 100);
            assert!(matches!((guest_width, host_width), (32, 32) | (64, 32) | (64, 64)));
            for &threads in &sizes {
                assert!((1..=256).contains(&threads));
                for name in cases.split(',') {
                    let body = codes(guest_width, name);
                    let tag = format!("{name}-{pair}-{threads}");
                    eprintln!("START\t{tag}");
                    let shader = {
                        struct Reset(Option<bool>);
                        impl Drop for Reset {
                            fn drop(&mut self) {
                                lower::TEST_HOST_WAVE32.set(self.0);
                            }
                        }
                        let _guard = Reset(lower::TEST_HOST_WAVE32.replace(Some(host_width == 32)));
                        build_select_cs(body, threads, guest_width == 64)
                    };
                    let c = crate::dxbc::Container::parse(&shader.dxil).expect("DXIL container");
                    let psv = c.part(crate::dxbc::FourCC::PSV0).expect("pipeline validation data");
                    let bound = |offset| crate::dxbc::u32_at(psv.data, offset).expect("PSV0 bound");
                    eprintln!("PROGRAM\t{tag}\t{}\t{}\t{}", bound(20), bound(24), shader.dxil.len());
                    let path = directory.join(format!("{tag}.dxil"));
                    assert!(!path.exists());
                    std::fs::write(path, &shader.dxil).unwrap();
                    let Some(host) = &host else { continue };
                    for (i, (exclude, lo, hi)) in [
                        (3, 0x8000_0001, 6),
                        (31, 0, 0xffff_ffff),
                        (32, 0xffff_ffff, 0),
                        (33, 0xaaaa_aaaa, 0x5555_5555),
                        (63, 0x0102_0408, 0x8040_2010),
                        (64, 0x3030_3333, 0x3030_3333),
                        (95, 0xe483_49a5, 0x231c_0dda),
                    ].into_iter().enumerate() {
                        let got = run_words(host, &shader, [exclude, 0, lo, hi], threads as usize)
                            .expect("select per thread");
                        let text: String = got.iter().map(|v| match v {
                            13 => '0',
                            29 => '1',
                            _ => panic!("unexpected output {v:#x}"),
                        }).collect();
                        eprintln!("READ\t{tag}\t{i}\t{exclude}\t{lo:08x}\t{hi:08x}\t{text}");
                    }
                }
            }
        }
    }
