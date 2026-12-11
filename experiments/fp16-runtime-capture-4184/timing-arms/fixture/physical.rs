    fn fp16_arm_device() -> (Option<Host>, std::path::PathBuf) {
        let requested = std::env::var("FP16_ARM_ADAPTER").unwrap();
        let (vendor, device_id, max_wave) = match requested.as_str() {
            "radeon" => (0x1002, 0x13c0, 64),
            "nvidia" => (0x10de, 0x2d59, 32),
            _ => panic!("unknown adapter {requested}"),
        };
        let output = std::path::PathBuf::from(std::env::var_os("FP16_ARM_OUTPUT").unwrap());
        crate::emit::set_host_nvidia(vendor == 0x10de);
        crate::emit::set_host_max_wave(max_wave);
        if std::env::var_os("FP16_ARM_EMIT_ONLY").is_some() {
            return (None, output);
        }
        let host = device(false).expect("a physical SM 6.6 device");
        // SAFETY: Query the descriptor of the live device's own adapter.
        let desc = unsafe {
            let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
            let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(host.device.GetAdapterLuid()).unwrap();
            adapter.GetDesc1().unwrap()
        };
        assert_eq!((desc.VendorId, desc.DeviceId), (vendor, device_id));
        assert_eq!(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32, 0);
        println!("adapter={vendor:04x}:{device_id:04x} flags={:#x}", desc.Flags);
        (Some(host), output)
    }
