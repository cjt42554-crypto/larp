// A fresh process supplies each environment. Only the table under the test root is reopened.
#[test]
fn warm_lookup_and_derived_names() {
    use std::cell::Cell;
    use super::super::{host::GraphicsState, make, manifest, samplers::Places};
    use windows::Win32::Graphics::{
        Direct3D12::D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE,
        Dxgi::Common::{DXGI_FORMAT_R8G8B8A8_UNORM, DXGI_FORMAT_R16G16B16A16_FLOAT},
    };

    let root = PathBuf::from(std::env::var_os("FIXTURE_ROOT").unwrap());
    let sources = PathBuf::from(std::env::var_os("FIXTURE_SHADERS").unwrap());
    assert_eq!(fs::read(root.join("fixture-marker")).unwrap(), b"synthetic-name-probe");
    let phase = std::env::var("FIXTURE_PHASE").unwrap();
    let seed = phase == "seed";
    let shader = |label: &str| fs::read(sources.join(label)).unwrap();
    let gfx = shader("GFX_ROOT.root");
    let different = shader("OTHER_ROOT.root");
    let cs_root = shader("COMPUTE_ROOT.root");
    let vs = shader("vertex.dxil");
    let ps = shader("pixel.dxil");
    let alt = shader("alternate.dxil");
    let gs = shader("geometry.dxil");
    let ms = shader("triangles.dxil");
    let cs = shader("compute.dxil");
    let other_cs = shader("alternate_compute.dxil");
    let empty = Places::none();
    let placed = Places::of(vec![1, 0, 0, 0]);
    let mut graphics = GraphicsState::default();
    graphics.topology = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    graphics.targets.NumRenderTargets = 1;
    graphics.targets.RTFormats[0] = DXGI_FORMAT_R8G8B8A8_UNORM;
    let state = graphics.describe();
    graphics.targets.RTFormats[0] = DXGI_FORMAT_R16G16B16A16_FLOAT;
    let high_precision = graphics.describe();
    let regular = || name("graphics", &gfx, &empty, &[&vs, &ps], &state);
    let names = [
        ("graphics", "graphics", regular()),
        ("quad", "graphics", name("graphics", &gfx, &empty, &[&vs, &ps], &format!("{state} quad mask"))),
        ("rectangles", "graphics", name("graphics rectangles", &gfx, &empty, &[&vs, &ps, &gs], &state)),
        ("mesh", "mesh", name("mesh triangles", &gfx, &empty, &[&ms, &ps], &state)),
        ("no-ps", "graphics", name("graphics", &gfx, &empty, &[&vs, &[]], &state)),
        ("compute", "compute", name("compute", &cs_root, &empty, &[&cs], "")),
    ];
    let controls = [
        ("root", name("graphics", &different, &empty, &[&vs, &ps], &state)),
        ("places", name("graphics", &gfx, &placed, &[&vs, &ps], &state)),
        ("pixel", name("graphics", &gfx, &empty, &[&vs, &alt], &state)),
        ("order", name("graphics", &gfx, &empty, &[&ps, &vs], &state)),
        ("kind", name("mesh triangles", &gfx, &empty, &[&vs, &ps], &state)),
        ("rtv", name("graphics", &gfx, &empty, &[&vs, &ps], &high_precision)),
        ("compute-alt", name("compute", &cs_root, &empty, &[&other_cs], "")),
    ];
    let mut seen = std::collections::HashSet::new();
    for (route, _, label) in &names {
        assert!(seen.insert(label.clone()), "{route}");
    }
    for (what, label) in &controls {
        assert!(seen.insert(label.clone()), "{what}");
        println!("\nALT\t{phase}\t{what}\t{label}");
    }
    let simulate = |store: &Store, label: &str, kind: &str, warming: bool| {
        let hit = Cell::new(0u32);
        let fresh = Cell::new(0u32);
        let (result, skipped) = unless_on_disk(warming, || {
            pipeline_in(
                Some(store), label, kind,
                |cached| {
                    match cached {
                        Some(data) => {
                            assert_eq!(data, BLOB_A);
                            hit.set(hit.get() + 1);
                        }
                        None => fresh.set(fresh.get() + 1),
                    }
                    Ok(Arc::<[u8]>::from(BLOB_A))
                },
                |object| Ok(object.clone()),
            )
        });
        if skipped {
            assert_eq!(result.unwrap_err().code(), E_ABORT);
        } else {
            assert_eq!(&*result.unwrap(), BLOB_A);
        }
        (fresh.get(), hit.get(), skipped)
    };
    for scope in ["windows", "wine"] {
        let store = if scope == "windows" {
            disk(&root, A)
        } else {
            Store::new(&root, Scope::Wine { pix: false, vkd3d: Some("1111111111111111") }, CAP)
        };
        let other = if scope == "windows" {
            disk(&root, WindowsIdentity { driver: A.driver + 1, ..A })
        } else {
            Store::new(&root, Scope::Wine { pix: false, vkd3d: Some("2222222222222222") }, CAP)
        };
        let dir = store.entries.as_deref().unwrap();
        let other_dir = other.entries.as_deref().unwrap();
        assert_ne!(dir, other_dir);
        for (index, (route, kind, label)) in names.iter().enumerate() {
            let file = path_of(dir, label);
            let other_file = path_of(other_dir, label);
            assert_eq!(file.strip_prefix(dir).unwrap(), other_file.strip_prefix(other_dir).unwrap());
            assert!(!other.on_disk(label));
            let manifest_file = root.join(format!("{scope}-{route}.manifest"));
            let before = if seed { None } else { Some(fs::read(&manifest_file).unwrap()) };
            let (header_key, translation, bytes, expected) =
                manifest::tests::process_index(before.as_deref(), index as u8, label, dir.file_name().unwrap().as_encoded_bytes());
            let listed = expected.is_some();
            if let Some(selected) = expected.as_ref() {
                assert_eq!(selected, label);
            }
            let resident = *kind == "compute";
            let was_present = store.on_disk(label);
            let pending = make::Pending::new(Vec::new(), None);
            let warming = pending.needs_blob_only(resident);
            assert_eq!(warming, !resident);
            let decision = manifest::warm_decision(
                manifest::Mode::On, warming, listed, listed && was_present,
            );
            let skip = decision == manifest::Warm::Skip;
            let described = Cell::new(false);
            let calls = Cell::new((0u32, 0u32, false));
            let outcome = make::warm_or_make(
                skip,
                || {
                    described.set(true);
                    let result = simulate(&store, label, kind, warming);
                    calls.set(result);
                    ((!result.2).then_some(()), result.2)
                },
                || pending.release_if_unasked(resident),
                || panic!("unexpected late demand"),
            );
            let (compiled, loaded, passed) = calls.get();
            if seed {
                assert!(!was_present && !skip);
                assert_eq!((compiled, loaded, passed), (1, 0, false));
                assert_eq!(outcome, Some(Some(())));
                let began = Instant::now();
                while !store.pending.lock().unwrap().is_empty() {
                    assert!(began.elapsed() < HANG_GUARD);
                    std::thread::sleep(Duration::from_millis(5));
                }
                assert!(!manifest_file.exists());
                fs::write(&manifest_file, bytes).unwrap();
            } else {
                assert!(was_present);
                assert_eq!(compiled, 0);
                assert_eq!(loaded, u32::from(resident));
                assert_eq!(passed, !resident && !listed);
                assert_eq!(described.get(), resident || !listed);
                assert_eq!(outcome, if resident { Some(Some(())) } else { None });
            }
            let saved = fs::read(&file).unwrap();
            assert_eq!(saved, [header(BLOB_A).as_slice(), BLOB_A].concat());
            assert_eq!(simulate(&store, label, kind, false), (0, 1, false));
            assert_eq!(fs::read(&file).unwrap(), saved);
            let relative = file.strip_prefix(&root).unwrap().to_string_lossy().replace('\\', "/");
            println!(
                "\nLOOKUP\t{phase}\t{scope}\t{route}\t{header_key}\t{translation}\t{label}\t{relative}\t{listed}\t{was_present}\t{skip}\t{}\t{passed}\t{compiled}\t{loaded}",
                described.get()
            );
        }
        for (_, name) in &controls {
            assert!(!store.on_disk(name));
        }
    }
}
