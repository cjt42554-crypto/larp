    #[test]
    #[ignore = "requires the recorded physical NVIDIA adapter and a scratch directory"]
    fn exercise_real_creation_and_cache() {
        use super::super::{blobs, manifest};
        use std::path::PathBuf;
        use std::fs;
        use windows::Win32::Graphics::Dxgi::{CreateDXGIFactory2, IDXGIAdapter1, IDXGIFactory4};
        let root = PathBuf::from(std::env::var_os("FIXTURE_ROOT").unwrap());
        let shaders = PathBuf::from(std::env::var_os("FIXTURE_SHADERS").unwrap());
        assert_eq!(fs::read(root.join("fixture-marker")).unwrap(), b"single-adapter-pso-probe");
        let phase = std::env::var("FIXTURE_PHASE").unwrap();
        let cold = phase == "seed";
        assert!(crate::host::on_wine());
        assert_eq!(blobs::dir(), None);
        blobs::use_pipeline_cache(root.clone());
        blobs::prepare_host();
        assert_eq!(std::env::var("VKD3D_CONFIG").unwrap(), "pipeline_library_app_cache");
        let mut device: Option<ID3D12Device> = None;
        // SAFETY: the optional adapter is null, and the out parameter is valid for this call.
        unsafe { D3D12CreateDevice(None, D3D_FEATURE_LEVEL_12_0, &mut device) }.expect("physical device");
        let device = device.unwrap();
        // SAFETY: the adapter is resolved from the live device's LUID. Both COM objects
        // remain live during the calls. The description is returned by value.
        let adapter = unsafe {
            let factory: IDXGIFactory4 = CreateDXGIFactory2(Default::default()).unwrap();
            let selected: IDXGIAdapter1 = factory.EnumAdapterByLuid(device.GetAdapterLuid()).unwrap();
            selected.GetDesc1().unwrap()
        };
        assert_eq!((adapter.VendorId, adapter.DeviceId), (0x10de, 0x2d59));
        assert_eq!(adapter.Flags & 2, 0);
        larp_shader::emit::set_host_nvidia(true);
        larp_shader::emit::set_host_max_wave(32);
        crate::indirect::prime_fixture(&device);
        let dir = blobs::entries_dir().expect("active driver scope");
        let folder = dir.file_name().unwrap().to_str().unwrap();
        assert!(folder.starts_with("blobs-") && folder.len() == 22, "{folder}");
        eprintln!("DEVICE\t{:04x}:{:04x}\t{folder}", adapter.VendorId, adapter.DeviceId);
        let source = |name: &str| fs::read(shaders.join(format!("{name}.dxil"))).unwrap();
        let vs = Shader::for_test("vertex", "0000000000000001", translated(HwStage::Vs, source("vertex"), 0, false), None);
        let ps = Shader::for_test("pixel", "0000000000000002", translated(HwStage::Ps, source("pixel"), 0, false), None);
        let other = Shader::for_test("pixel", "0000000000000003", translated(HwStage::Ps, source("alternate"), 0, false), None);
        let compute = |id, code| {
            let mut body = translated(HwStage::Cs, source(code), 0, false);
            body.host.root_uavs.push(0);
            body.stores = true;
            Shader::for_test("compute", id, body, None)
        };
        let cs = compute("0000000000000004", "root-compute");
        let changed = compute("0000000000000005", "root-changed");
        let state = |format| {
            let mut g = GraphicsState::default();
            g.topology = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
            g.depth.DepthEnable = false.into();
            g.depth.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ZERO;
            g.targets.NumRenderTargets = 1;
            g.targets.RTFormats[0] = format;
            g
        };
        let g = state(DXGI_FORMAT_R8G8B8A8_UNORM);
        let different = state(windows::Win32::Graphics::Dxgi::Common::DXGI_FORMAT_R16G16B16A16_FLOAT);
        let cases = [
            ("graphics", vec![vs.clone(), ps.clone()], Some(&g)),
            ("pixel", vec![vs.clone(), other], Some(&g)),
            ("rtv", vec![vs, ps], Some(&different)),
            ("compute", vec![cs], None),
            ("cs-other", vec![changed], None),
        ];
        let mut unique = std::collections::HashSet::new();
        for (i, (route, stages, graphics)) in cases.iter().enumerate() {
            let index = root.join(format!("route-{route}.manifest"));
            let prior = if cold { None } else { Some(fs::read(&index).unwrap()) };
            let (header, setting, _, expected) = manifest::tests::process_index(
                prior.as_deref(), i as u8, "00000000000000000000000000000000", folder.as_bytes(),
            );
            let make = || HostPipeline::make_on(&device, false, false, false, || {}, stages, *graphics, false);
            let warming = graphics.is_some();
            let listed = expected.is_some();
            let disk = expected.as_ref().is_some_and(|label| blobs::on_disk(label));
            let skip = manifest::warm_decision(manifest::Mode::On, warming, listed, disk) == manifest::Warm::Skip;
            let _ = blobs::take_last_name();
            eprintln!("BEGIN\t{phase}\t{route}\twarm");
            let (label, passed) = if skip {
                (expected.clone().unwrap(), false)
            } else {
                let (made, passed) = blobs::unless_on_disk(warming, make);
                assert_eq!(passed, !cold && warming);
                assert_eq!(made.is_some(), !passed);
                (blobs::take_last_name().expect("production PSO name"), passed)
            };
            assert!(unique.insert(label.clone()));
            if let Some(expected) = expected {
                assert_eq!(label, expected);
            }
            if cold {
                let (_, _, data, _) = manifest::tests::process_index(None, i as u8, &label, folder.as_bytes());
                assert!(!index.exists());
                fs::write(&index, data).unwrap();
            }
            let size = blobs::wait_for_fixture_entry(&label);
            eprintln!("BEGIN\t{phase}\t{route}\tresident");
            let named = make().expect("resident pipeline missing");
            let resident = blobs::take_last_name().unwrap();
            assert_eq!(label, resident);
            drop(named);
            assert_eq!(blobs::wait_for_fixture_entry(&label), size);
            eprintln!("DRIVER\t{phase}\t{route}\t{header}\t{setting}\t{folder}\t{label}\t{size}\t{listed}\t{skip}\t{passed}");
        }
    }
