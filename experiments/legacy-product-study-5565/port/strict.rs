        mod strict_legacy_mul {
            use super::*;
            use larp_core::wine::on_wine;

            const REVISION: &str = "@REVISION@";
            const HAS_AMD_WINE_GATE: bool = @HAS_GATE@;
            const PLUS_ZERO: u32 = 0;
            const MINUS_ZERO: u32 = 0x8000_0000;
            const QNAN: u32 = 0x7fc0_1234;
            const SNAN: u32 = 0x7f80_0035;
            const INF: u32 = f32::INFINITY.to_bits();
            const NEG_INF: u32 = f32::NEG_INFINITY.to_bits();
            const NEG3: u32 = (-3.0_f32).to_bits();
            const NEG3_I32: u32 = (-3_i32) as u32;
            const POS5: u32 = 5.0_f32.to_bits();
            const NEG6: u32 = (-6.0_f32).to_bits();
            const POS6: u32 = 6.0_f32.to_bits();

            #[derive(Clone, Copy, Debug)]
            enum Expected {
                Bits(u32),
                NaN,
            }

            impl Expected {
                fn matches(self, bits: u32) -> bool {
                    match self {
                        Self::Bits(expected) => bits == expected,
                        Self::NaN => f32::from_bits(bits).is_nan(),
                    }
                }
            }

            const fn bits(a: u32, b: u32, result: u32) -> (u32, u32, Expected) {
                (a, b, Expected::Bits(result))
            }

            // GFX10 VOP3 encodes the VOP2 `v_mul_legacy_f32` opcode at 0x100 + 0x07.
            // Its independent source fields let the fixture put a literal on the right.
            const fn mul_e64(src0: u16, src1: u16) -> [u32; 2] {
                [0x35 << 26 | 0x107 << 16, ((src1 as u32) << 9) | src0 as u32]
            }

            struct Program {
                name: &'static str,
                code: &'static [u32],
                cases: &'static [(u32, u32, Expected)],
            }

            const RIGHT_NEG_ZERO: [u32; 3] = {
                let [first, second] = mul_e64(257, 255);
                [first, second, MINUS_ZERO]
            };
            const ZERO_CASES: &[(u32, u32, Expected)] = &[
                bits(NEG3, 0, PLUS_ZERO), bits(POS5, 0, PLUS_ZERO),
                bits(INF, 0, PLUS_ZERO), bits(NEG_INF, 0, PLUS_ZERO),
                bits(QNAN, 0, PLUS_ZERO), bits(SNAN, 0, PLUS_ZERO),
            ];
            const PROGRAMS: &[Program] = &[
                Program {
                    name: "signed-signed",
                    code: &[vop1(0x005, 3, 257), vop1(0x005, 4, 258), vop2(0x07, 0, 4, 259)],
                    cases: &[bits(NEG3_I32, 0, PLUS_ZERO), bits(0, NEG3_I32, PLUS_ZERO), bits(3, 0, PLUS_ZERO), bits(NEG3_I32, 2, NEG6)],
                },
                Program {
                    name: "signed-unsigned",
                    code: &[vop1(0x005, 3, 257), vop1(0x006, 4, 258), vop2(0x07, 0, 4, 259)],
                    cases: &[bits(NEG3_I32, 0, PLUS_ZERO), bits(0, u32::MAX, PLUS_ZERO), bits(NEG3_I32, 2, NEG6)],
                },
                Program {
                    name: "dynamic",
                    code: &[vop2(0x07, 0, 2, 257)],
                    cases: &[
                        bits(NEG3, PLUS_ZERO, PLUS_ZERO), bits(PLUS_ZERO, NEG3, PLUS_ZERO),
                        bits(POS5, MINUS_ZERO, PLUS_ZERO), bits(MINUS_ZERO, POS5, PLUS_ZERO),
                        bits(MINUS_ZERO, MINUS_ZERO, PLUS_ZERO), bits(PLUS_ZERO, INF, PLUS_ZERO),
                        bits(NEG_INF, MINUS_ZERO, PLUS_ZERO), bits(MINUS_ZERO, QNAN, PLUS_ZERO),
                        bits(QNAN, PLUS_ZERO, PLUS_ZERO), bits(PLUS_ZERO, SNAN, PLUS_ZERO),
                        bits(SNAN, MINUS_ZERO, PLUS_ZERO), bits(NEG3, NEG_INF, INF),
                        bits(NEG3, NEG3, 9.0_f32.to_bits()), (QNAN, POS5, Expected::NaN),
                    ],
                },
                Program {
                    name: "left-negative-constant",
                    code: &[vop2(0x07, 0, 1, 245)],
                    cases: &[
                        bits(PLUS_ZERO, 0, PLUS_ZERO), bits(MINUS_ZERO, 0, PLUS_ZERO),
                        bits(NEG3, 0, POS6), (QNAN, 0, Expected::NaN),
                    ],
                },
                Program {
                    name: "right-positive-constant",
                    code: &mul_e64(257, 244),
                    cases: &[
                        bits(PLUS_ZERO, 0, PLUS_ZERO), bits(MINUS_ZERO, 0, PLUS_ZERO),
                        bits(NEG3, 0, NEG6), (SNAN, 0, Expected::NaN),
                    ],
                },
                Program {
                    name: "left-literal-zero",
                    code: &[vop2(0x07, 0, 1, 128)],
                    cases: ZERO_CASES,
                },
                Program {
                    name: "right-literal-zero",
                    code: &mul_e64(257, 128),
                    cases: ZERO_CASES,
                },
                Program {
                    name: "right-literal-negzero",
                    code: &RIGHT_NEG_ZERO,
                    cases: ZERO_CASES,
                },
            ];

            #[derive(Clone, Copy)]
            struct Profile {
                label: &'static str,
                nvidia: bool,
                max_wave: u32,
                amd_on_wine: bool,
            }

            fn set_profile(profile: Profile) {
                lower::set_host_nvidia(profile.nvidia);
                lower::set_host_max_wave(profile.max_wave);
                lower::set_host_amd(!profile.nvidia);
                @OVERRIDE@
            }

            fn identify(host: &Host) -> Result<(DXGI_ADAPTER_DESC1, D3D12_FEATURE_DATA_D3D12_OPTIONS1), String> {
                let mut wave = D3D12_FEATURE_DATA_D3D12_OPTIONS1::default();
                // SAFETY: the queried LUID belongs to the live device, and the feature output is
                // a D3D12 options structure of the corresponding size.
                unsafe {
                    host.device.CheckFeatureSupport(
                        D3D12_FEATURE_D3D12_OPTIONS1,
                        (&raw mut wave).cast(),
                        size_of_val(&wave) as u32,
                    ).map_err(|err| err.to_string())?;
                    let factory: IDXGIFactory4 = CreateDXGIFactory2(Default::default()).map_err(|err| err.to_string())?;
                    let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).map_err(|err| err.to_string())?;
                    let desc = adapter.GetDesc1().map_err(|err| err.to_string())?;
                    Ok((desc, wave))
                }
            }

            fn translation_marker(profile: Profile, mode: &str) {
                println!(
                    "PROFILE revision={REVISION} mode={mode} name={} nvidia={} declared_wave_max={} wave64_branch={} amd_wine_input={} amd_wine_gate_present={HAS_AMD_WINE_GATE} host_float={} enabled={}",
                    profile.label, lower::host_nvidia(), profile.max_wave, lower::host_runs_wave64(),
                    profile.amd_on_wine, lower::host_float_bits(), @ENABLED@,
                );
            }

            fn execute(host: &Host, profile: Profile, mode: &str) -> usize {
                set_profile(profile);
                translation_marker(profile, mode);
                let mut total = 0;
                let mut failures = 0;
                for program in PROGRAMS {
                    let shader = build_valu_cs(program.code);
                    let input: Vec<_> = program.cases.iter().map(|&(a, b, _)| [a, b, 0, 0]).collect();
                    let readback = run(host, &shader, &input, None).expect("synthetic device readback");
                    assert_eq!(readback.len(), program.cases.len());
                    let mut bad = 0;
                    for (&(a, b, expected), got) in program.cases.iter().zip(readback) {
                        if !expected.matches(got) {
                            println!("MISMATCH profile={} program={} a={a:08x} b={b:08x} got={got:08x} expected={expected:?}", profile.label, program.name);
                            bad += 1;
                        }
                    }
                    failures += bad;
                    total += program.cases.len();
                    println!("READBACK profile={} program={} cases={} failures={bad} dxil_bytes={}", profile.label, program.name, program.cases.len(), shader.dxil.len());
                }
                assert_eq!(total, 47);
                println!("SUMMARY revision={REVISION} mode={mode} profile={} checked={total} failures={failures}", profile.label);
                failures
            }

            #[test]
            #[ignore = "Run alone on a physical D3D12 adapter"]
            fn physical_and_forced_profiles() {
                let _lock = crate::emit::host::GPU_TEST_LOCK.lock().unwrap_or_else(|e| e.into_inner());
                let Ok(host) = device(false).inspect_err(|err| eprintln!("SKIP no physical adapter: {err}")) else { return };
                let Ok((desc, wave)) = identify(&host).inspect_err(|err| eprintln!("SKIP no adapter capability receipt: {err}")) else { return };
                if desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32 != 0 || !wave.WaveOps.as_bool() || wave.WaveLaneCountMax == 0 {
                    eprintln!("SKIP software adapter or missing wave capabilities");
                    return;
                }
                let wine = on_wine();
                assert!(wine && matches!(desc.VendorId, 0x1002 | 0x10de));
                println!("DEVICE revision={REVISION} vendor={:04x} device={:04x} wave_min={} wave_max={} wine={wine}", desc.VendorId, desc.DeviceId, wave.WaveLaneCountMin, wave.WaveLaneCountMax);
                let amd = desc.VendorId == 0x1002;
                let measured = Profile {
                    label: "real-host-configuration",
                    nvidia: desc.VendorId == 0x10de,
                    max_wave: wave.WaveLaneCountMax,
                    amd_on_wine: amd && wine,
                };
                let mut failures = execute(&host, measured, "physical-actual");
                if amd {
                    let label = "forced-operand-form-off";
                    let other_gate = Profile { label, amd_on_wine: !measured.amd_on_wine, ..measured };
                    failures += execute(&host, other_gate, "physical-forced-translation");
                }
                if amd && measured.max_wave != 32 {
                    let wave32 = Profile { label: "forced-translator-wave32", max_wave: 32, ..measured };
                    failures += execute(&host, wave32, "physical-forced-translation");
                }
                set_profile(measured);
                assert_eq!(failures, 0, "strict DX9 legacy multiplication mismatches");
            }

            #[test]
            #[ignore = "DXIL-only profiles. Set PR5565_DXIL_DIR to an existing directory"]
            fn translation_only_profiles() {
                let _lock = crate::emit::host::GPU_TEST_LOCK.lock().unwrap_or_else(|e| e.into_inner());
                let Some(dir) = std::env::var_os("PR5565_DXIL_DIR") else {
                    eprintln!("SKIP no DXIL destination");
                    return;
                };
                let dir = std::path::PathBuf::from(dir);
                for profile in [
                    Profile { label: "amd-wave64-wine", nvidia: false, max_wave: 64, amd_on_wine: true },
                    Profile { label: "amd-wave64-form-off", nvidia: false, max_wave: 64, amd_on_wine: false },
                    Profile { label: "amd-wave32", nvidia: false, max_wave: 32, amd_on_wine: true },
                    Profile { label: "nvidia-wave32", nvidia: true, max_wave: 32, amd_on_wine: false },
                ] {
                    set_profile(profile);
                    translation_marker(profile, "translation-only");
                    for program in PROGRAMS {
                        let name = format!("{REVISION}-{}-{}.dxil", profile.label, program.name);
                        let shader = build_valu_cs(program.code);
                        std::fs::write(dir.join(name), shader.dxil).expect("write synthetic DXIL");
                    }
                }
            }
        }
