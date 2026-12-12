//! Check the translation component of the warm manifest in a fresh process.
#[test]
#[ignore = "one isolated host profile per process"]
fn translation_digest() {
    let wave: u32 = std::env::var("CHECK_WAVE").unwrap().parse().unwrap();
    crate::descriptor::host::probe_view_limit();
    larp_shader::emit::set_host_nvidia(false);
    larp_shader::emit::set_host_max_wave(wave);
    larp_shader::emit::set_host_amd(true);
    let gate = larp_shader::emit::legacy_mul_host();
    assert_eq!(gate, wave == 64);
    let digest = blake3::Hash::from(super::translation_settings());
    println!("MANIFEST_CHECK wave={wave} gate={} digest={}", u8::from(gate), digest.to_hex());
}
