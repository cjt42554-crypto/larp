//! Exercise the existing cache with one authored container key across processes.
use super::*;

#[test]
#[ignore = "requires a scratch cache and the two authored shader results"]
fn persist_one_translation() {
    let dir = std::path::PathBuf::from(std::env::var_os("CHECK_DIR").expect("scratch directory"));
    let gate = match std::env::var("CHECK_GATE").unwrap().as_str() {
        "1" => true,
        "0" => false,
        _ => panic!("unknown gate"),
    };
    let wave: u32 = std::env::var("CHECK_WAVE").unwrap().parse().unwrap();
    assert!(wave == 32 || wave == 64);

    // Initialize the device first. Keep the device, view limits and all
    // switches identical, changing only the translator's test profile.
    crate::descriptor::host::probe_view_limit();
    larp_shader::emit::set_host_nvidia(false);
    larp_shader::emit::set_host_max_wave(wave);
    larp_shader::emit::set_host_amd_on_wine(gate);
    assert_eq!(larp_shader::emit::host_waves_of_64(), wave == 64);
    assert!(!larp_shader::emit::host_nvidia());
    let identity = *build();

    let a = std::fs::read(dir.join("off.dxil")).unwrap();
    let b = std::fs::read(dir.join("on.dxil")).unwrap();
    assert_ne!(a, b);
    let expected = if gate && wave == 64 { &b } else { &a };
    let cache = Cache::open(&dir.join("cache")).expect("isolated cache");
    let container = b"authored-legacy-mul-left-negative-constant";
    let called = AtomicBool::new(false);
    let result = cached(
        &cache,
        "shader.dxil",
        &identity,
        larp_shader::emit::host_uses_wave32(),
        false,
        &[0; 32],
        container,
        |input| {
            assert_eq!(input, container);
            called.store(true, Ordering::Relaxed);
            Ok(HostShader {
                stage: HwStage::Cs,
                dxil: expected.clone(),
                user_data: Vec::new(),
                samplers: Vec::new(),
                static_samplers: Vec::new(),
                root_cbvs: Vec::new(),
                root_srvs: Vec::new(),
                root_uavs: Vec::new(),
                root_indexed_views: Vec::new(),
                half_views: Vec::new(),
                half_accesses: 0,
                lds_meetings: [0, 0],
                constant_reads: Vec::new(),
                slot_views: Vec::new(),
            })
        },
    )
    .expect("cache round trip");
    let served = if result.dxil == a {
        "off"
    } else if result.dxil == b {
        "on"
    } else {
        "unexpected"
    };
    println!(
        "CACHE_CHECK wave={wave} gate={} build={} converted={} served={served} correct={}",
        u8::from(gate),
        blake3::Hash::from(identity).to_hex(),
        u8::from(called.load(Ordering::Relaxed)),
        u8::from(result.dxil == *expected),
    );
    assert!(
        result.dxil.as_slice() == expected.as_slice(),
        "the requested profile must get its own result"
    );
}
