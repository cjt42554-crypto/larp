#[derive(Clone, Copy)]
struct Boundary<'a> {
    name: &'a str,
    edge: u32,
    u: u32,
    v: u32,
    lod: u32,
    native: &'a str,
}

#[test]
#[ignore = "standalone host comparison to the native GFX1036 fixture"]
fn compare_native_precision_inputs() {
    let input = std::fs::read_to_string(std::env::var_os("MIP_INPUT").expect("inputs")).unwrap();
    let output = PathBuf::from(std::env::var_os("MIP_OUTPUT").expect("outputs"));
    let control = std::env::var_os("MIP_CONTROL").map(|p| std::fs::read(p).unwrap());
    let host = checked_host();
    let mut matrix: BTreeMap<_, Vec<Boundary<'_>>> = BTreeMap::new();
    for line in input.lines().skip(1) {
        let values: Vec<_> = line.split('\t').collect();
        let [group, case, width, edge, w0, w1, w2, w3, u, v, lod, native] = <[&str; 12]>::try_from(values).unwrap();
        let hex = |bits| u32::from_str_radix(bits, 16).unwrap();
        let words = [w0, w1, w2, w3].map(hex);
        assert!(matches!(words, [0x92 | 0x0800_0092, 0, 0 | 0x0400_0000, 0]));
        let sampler = StaticSampler::from_words(words);
        assert_eq!(sampler.address, [3; 3]);
        assert_eq!(sampler.filter, 0);
        assert_eq!((sampler.mip_lod_bias, sampler.min_lod, sampler.max_lod), (0.0, 0.0, 0.0));
        let width = width.parse::<u32>().unwrap();
        assert!(width == 20 || width == 32);
        let boundary = Boundary { name: case, edge: edge.parse().unwrap(), u: hex(u), v: hex(v), lod: hex(lod), native };
        assert!(matches!(boundary.v, 0x3E00_0000 | 0x3F20_0000));
        assert_eq!(boundary.lod, 0);
        assert!((0.0..1.0).contains(&f32::from_bits(boundary.u)));
        matrix.entry((group, width, words)).or_default().push(boundary);
    }
    assert_eq!(matrix.len(), 8);
    let mut log = String::from("group\tcase\tpath\twidth\tedge\ttrunc\tmip_filter\tu\tv\tlod\tnative_bits\td3d_bits\tx\ty\n");
    for ((group, width, words), samples) in matrix {
        let guest = guest_shader(words, false);
        let trunc = words[0] >> 27 & 1;
        let mip_filter = words[2] >> 26 & 3;
        std::fs::write(output.join(format!("{group}-trunc{trunc}.dxil")), &guest.dxil).unwrap();
        let texture = Typed { slot: 1, format: DXGI_FORMAT_R32_FLOAT, stride: 0,
                              view: TestView::PrecisionTexture { width } };
        let coords: Vec<_> = samples.iter().map(|s| [s.u, s.v, s.lod, 32]).collect();
        let mut shaders = vec![("guest", guest)];
        if let Some(dxil) = &control {
            shaders.push(("dxc", hlsl_shader(dxil.clone(), words)));
        }
        for (path, shader) in shaders {
            let outputs = run(&host, &shader, &coords, Some(texture)).unwrap_or_else(|e| panic!("{group} {path}: {e}"));
            assert_eq!(outputs.len(), samples.len());
            for (sample, got) in samples.iter().zip(outputs) {
                let value = f32::from_bits(got);
                assert!(value.is_finite() && value >= 0.0 && value.fract() == 0.0);
                let (x, y) = (value as u32 % 128, value as u32 / 128);
                assert!(x < width && y < 4);
                assert_eq!(y, (4.0 * f32::from_bits(sample.v)) as u32);
                writeln!(log, "{group}\t{}\t{path}\t{width}\t{}\t{trunc}\t{mip_filter}\t{:08x}\t{:08x}\t{:08x}\t{}\t{got:08x}\t{x}\t{y}",
                         sample.name, sample.edge, sample.u, sample.v, sample.lod, sample.native).unwrap();
            }
        }
    }
    std::fs::write(output.join("readback.tsv"), log).unwrap();
}
