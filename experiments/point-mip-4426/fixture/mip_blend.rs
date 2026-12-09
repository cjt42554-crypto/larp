use super::*;

#[test]
#[ignore = "standalone mip-linear texture readback fixture"]
fn sample_linear_mips() {
    let output = PathBuf::from(std::env::var_os("MIP_OUTPUT").expect("output path"));
    let host = checked_host();
    let words = [0x92, 3 << 20, 2 << 26, 0];
    assert_eq!((words[0] >> 27 & 1, words[2] >> 20 & 0xf), (0, 0));
    let sampler = StaticSampler::from_words(words);
    assert_eq!(sampler.filter, 1, "MIN_MAG_POINT_MIP_LINEAR");
    assert_eq!((sampler.mip_lod_bias, sampler.min_lod, sampler.max_lod), (0.0, 0.0, 3.0));
    let shader = guest_shader(words, false);
    let shader_path = output.join("mip-linear.dxil");
    std::fs::write(shader_path, &shader.dxil).unwrap();
    let mut shaders = vec![("guest", shader)];
    if let Some(dxil) = std::env::var_os("MIP_CONTROL") {
        shaders.push(("dxc", hlsl_shader(std::fs::read(dxil).unwrap(), words)));
    }
    let mut cases = Vec::new();
    for (name, u, expected_pair) in [
        ("well_below", ((20.0 - 3.0 / 256.0) / 40.0) as f32, [39, 19]),
        ("near_shared_edge", f32::from_bits(0x3effe99a), [39, 20]),
        ("well_above", ((20.0 + 3.0 / 256.0) / 40.0) as f32, [40, 20]),
    ] {
        for (width, x) in [80, 40].into_iter().zip(expected_pair) {
            let texel = ((u as f64 * width as f64 * 64.0).round_ties_even() / 64.0).floor() as u32;
            assert_eq!(texel, x);
        }
        for lod in [0.25f32, 0.75f32] {
            cases.push((name, u, lod, expected_pair));
        }
    }
    let coords: Vec<_> = cases.iter()
        .map(|(_, u, lod, _)| [u.to_bits(), 0.5f32.to_bits(), lod.to_bits(), 32])
        .collect();
    let texture = Typed {
        slot: 1, format: DXGI_FORMAT_R32_FLOAT, stride: 0, read: None, texture: Some((WIDTH, LEVELS)),
    };
    let mut readback = String::from("case\tpath\tu_bits\tlod_bits\tvalue_bits\tfine_x\tcoarse_x\twant_bits\twant_fine_x\twant_coarse_x\n");
    for (path, shader) in shaders {
        let observed = run(&host, &shader, &coords, Some(texture)).unwrap_or_else(|e| panic!("{path}: {e}"));
        assert_eq!(observed.len(), cases.len());
        for ((name, u, lod, [want_fine, want_coarse]), got) in cases.iter().copied().zip(observed) {
            let mixed = |fine, coarse| ((1.0 - lod) * fine as f32 + lod * (1024 + coarse) as f32).to_bits();
            let want = mixed(want_fine, want_coarse);
            let possibilities: Vec<_> = [39, 40].into_iter().flat_map(|fine| {
                [19, 20].into_iter().filter(move |&coarse| mixed(fine, coarse) == got)
                    .map(move |coarse| (fine, coarse))
            }).collect();
            let [(fine, coarse)] = possibilities.as_slice() else { panic!("{name} {got:08x}") };
            writeln!(readback, "{name}\t{path}\t{:08x}\t{:08x}\t{got:08x}\t{fine}\t{coarse}\t{want:08x}\t{want_fine}\t{want_coarse}",
                     u.to_bits(), lod.to_bits()).unwrap();
        }
    }
    std::fs::write(output.join("mip-linear.tsv"), readback).unwrap();
}
