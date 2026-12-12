// Experimental observer for generated GFX1036 compute programs, appended only in test exports.
fn lane_native(code: Vec<u8>, threads: [u32; 3], wave64: bool) -> NativeProgram {
    let components = if threads[2] > 1 {
        2
    } else if threads[1] > 1 {
        1
    } else {
        0
    };
    NativeProgram {
        stage: HwStage::Cs,
        wave64,
        vgprs: 32,
        layout: vec![
            RootParam {
                root: RootType::Constants,
                table_offset_dwords: 0,
                sgprs: 4,
                base_register: 0,
                user_data: 0,
                slot: 0,
            },
            RootParam {
                root: RootType::Table,
                table_offset_dwords: 0,
                sgprs: 1,
                base_register: 0,
                user_data: 4,
                slot: 1,
            },
        ],
        used: vec![UsedResource {
            kind: ResourceType::Uav,
            root: RootType::Table,
            table_offset_dwords: 0,
            lower_bound: 0,
            stride: 0,
            dwords: 4,
            user_data: 4,
            slot: 1,
        }],
        io: StageIo::Cs(ComputeIo {
            rsrc2: (5 << 1) | (components << 11),
            threads,
        }),
        code,
    }
}

fn lane_emit(native: &NativeProgram, cap: u32) -> Result<HostShader, ShaderError> {
    struct Restore(Option<bool>);
    impl Drop for Restore {
        fn drop(&mut self) {
            lower::TEST_HOST_WAVE32.set(self.0);
        }
    }
    let _restore = Restore(lower::TEST_HOST_WAVE32.replace(Some(cap == 32)));
    let p = ir::build(&native.code, native.wave64, native.vgprs)?;
    let st = structure::structure(&p)?;
    let res = resource::track(&p, &native.layout, native.stage, Some(&st))?;
    let io = io::raise(&p, native)?;
    let c = crate::dxbc::Container {
        digest: [0; 16],
        version: (1, 0),
        size: 0,
        parts: Vec::new(),
        raw: &[],
    };
    super::emit(&c, native, &p, &st, &io, &res)
}

fn lane_words(line: &str) -> Vec<u32> {
    line.split(',')
        .map(|s| u32::from_str_radix(s, 16).expect("hex fixture word"))
        .collect()
}

#[test]
#[ignore = "standalone synthetic first-lane campaign"]
fn generated_lane_programs() {
    use std::io::Write as _;
    use std::path::PathBuf;
    let from = PathBuf::from(std::env::var_os("PROBE_FIXTURES").expect("fixtures path"));
    let out = PathBuf::from(std::env::var_os("PROBE_RESULTS").expect("results path"));
    let timing = std::env::var_os("PROBE_COST").is_some();
    let physical = std::env::var_os("PROBE_GPU").is_some();
    let reverse = std::env::var_os("PROBE_REVERSE").is_some();
    let only32 = std::env::var_os("PROBE_MAX32").is_some();
    assert!(!(timing && physical));
    #[cfg(windows)]
    let host = if physical {
        match super::buffer_tests::gpu::device(false) {
            Ok(x) => Some(x),
            Err(e) => {
                eprintln!("no suitable device ({e}), skipping generated lane programs");
                return;
            }
        }
    } else {
        None
    };
    #[cfg(not(windows))]
    assert!(!physical);
    let table = std::fs::read_to_string(&from).expect("generated fixtures");
    let mut lines: Vec<_> = table.lines().skip(1).collect();
    if reverse {
        lines.reverse();
    }
    let mut report = std::fs::File::create_new(out.join("records.tsv")).expect("new receipt");
    writeln!(
        report,
        "case\tguest\tprofile\tsize\tminimum\tmaximum\tthreads\tbytes\tblake3\tcount\tns"
    )
    .unwrap();
    let mut count = 0;
    for line in lines {
        let columns: Vec<_> = line.split('\t').collect();
        assert_eq!(columns.len(), 7);
        let id = columns[0];
        assert!(id.bytes().all(|x| x.is_ascii_alphanumeric() || x == b'-'));
        let guest: u32 = columns[1].parse().unwrap();
        let profile: u32 = columns[2].parse().unwrap();
        if only32 && profile > 32 {
            continue;
        }
        let dims: [u32; 3] = columns[3]
            .split('x')
            .map(|d| d.parse().unwrap())
            .collect::<Vec<_>>()
            .try_into()
            .unwrap();
        let size: u32 = dims.iter().product();
        assert!(
            matches!(guest, 32 | 64) && matches!(profile, 32 | 64) && (1..=1024).contains(&size)
        );
        let code = lane_words(columns[4])
            .into_iter()
            .flat_map(u32::to_le_bytes)
            .collect();
        let native = lane_native(code, dims, guest == 64);
        let result = match lane_emit(&native, profile) {
            Ok(shader) => shader,
            Err(ShaderError::Unsupported { offset, what })
                if id.starts_with("implicit--")
                    && matches!(what, "a constant lane mask" | "an opaque lane mask") =>
            {
                let reason = if what == "a constant lane mask" {
                    "constant"
                } else {
                    "opaque"
                };
                writeln!(
                    report,
                    "{id}\t{guest}\t{profile}\t{size}\t-\t-\t-\t0\t{reason}-{offset}\t0\t0"
                )
                .unwrap();
                count += 1;
                continue;
            }
            Err(e) => panic!("translation {id} failed: {e:?}"),
        };
        let bytes = &result.dxil;
        let c = crate::dxbc::Container::parse(bytes).expect("DXIL container");
        let psv = c.part(crate::dxbc::FourCC::PSV0).expect("PSV0").data;
        let read = |k: usize| crate::dxbc::u32_at(psv, k).expect("runtime field");
        let (lo, hi, shape) = (
            read(20),
            read(24),
            format!("{}x{}x{}", read(40), read(44), read(48)),
        );
        let mut reps = 0usize;
        let mut ns = 0u128;
        if timing {
            reps = columns[6].parse().expect("iterations");
            for _ in 0..3 {
                assert_eq!(lane_emit(&native, profile).unwrap(), result);
            }
            let mut total = 0;
            let start = std::time::Instant::now();
            for _ in 0..reps {
                let next = lane_emit(std::hint::black_box(&native), profile).unwrap();
                total += std::hint::black_box(next).dxil.len();
            }
            ns = start.elapsed().as_nanos();
            assert_eq!(total, bytes.len() * reps);
        } else {
            std::fs::write(out.join(format!("{id}.dxil")), bytes).expect("write DXIL");
            let mut bindings = result.clone();
            bindings.dxil.clear();
            std::fs::write(out.join(format!("{id}.bind")), format!("{bindings:?}\n"))
                .expect("write bindings");
        }
        writeln!(
            report,
            "{id}\t{guest}\t{profile}\t{size}\t{lo}\t{hi}\t{shape}\t{}\t{}\t{reps}\t{ns}",
            bytes.len(),
            blake3::hash(bytes)
        )
        .unwrap();
        #[cfg(windows)]
        if let Some(ref host) = host {
            for (i, root) in columns[5].split('/').enumerate() {
                let args = lane_words(root).try_into().expect("four constants");
                // A mask in a scalar byte offset writes either indices [0,n) or [1,n+1).
                // Leave space for both and compare only the fully written interior.
                let pad = usize::from(id.starts_with("offset--"));
                let got =
                    super::buffer_tests::gpu::run_words(host, &result, args, size as usize + pad)
                        .unwrap_or_else(|e| panic!("{id} dispatch failed: {e}"));
                let packed = got[pad..size as usize]
                    .iter()
                    .copied()
                    .flat_map(u32::to_le_bytes)
                    .collect::<Vec<_>>();
                assert_eq!(packed.len(), 4 * (size as usize - pad));
                std::fs::write(out.join(format!("{id}.{i}.bin")), packed)
                    .expect("store GPU values");
            }
        }
        count += 1;
    }
    assert!(count > 0);
    eprintln!("LANE_COUNT {count}");
}
