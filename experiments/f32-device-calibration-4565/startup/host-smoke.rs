
#[cfg(test)]
mod fma_production_smoke {
    use super::*;

    #[test]
    #[ignore = "requires a pinned Wine/VKD3D prefix and a physical graphics adapter"]
    fn verify_precise_fma_policy_through_host() {
        assert!(!larp_shader::emit::host_precise_f32_fma(), "fresh process starts ordinary");
        let started = std::time::Instant::now();
        let runtime = host().expect("initialize the production host singleton");
        let startup_us = started.elapsed().as_micros();
        let wine = on_wine();
        assert!(wine);
        // SAFETY: query the adapter underlying the production device by its own LUID.
        let desc = unsafe {
            let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
            let adapter: IDXGIAdapter1 = factory.EnumAdapterByLuid(runtime.device.GetAdapterLuid()).unwrap();
            adapter.GetDesc1().unwrap()
        };
        assert_eq!(desc.Flags & (DXGI_ADAPTER_FLAG_SOFTWARE.0 | DXGI_ADAPTER_FLAG_REMOTE.0) as u32, 0);
        let expected_pci = std::env::var("LARP_FMA_VERIFY_PCI").unwrap();
        let observed_pci = format!("{:04x}:{:04x}", desc.VendorId, desc.DeviceId);
        assert_eq!(observed_pci, expected_pci);
        let precise = larp_shader::emit::host_precise_f32_fma();
        let expected = std::env::var("LARP_FMA_VERIFY_PRECISE").unwrap();
        assert!(expected == "0" || expected == "1");
        assert_eq!(precise, expected == "1");
        assert!(std::ptr::eq(runtime, host().unwrap()), "same initialized host");
        assert_eq!(larp_shader::emit::host_precise_f32_fma(), precise);
        println!("PRODUCTION_FMA_HOST PCI={observed_pci} FLAGS={:#x} WINE={wine} PRECISE={precise} STARTUP_US={startup_us}", desc.Flags);
    }
}
