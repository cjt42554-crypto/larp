// A process-local translation fixture. No programs from this test are dispatched.
fn first_lane_job(label: &str, depth: usize, guest64: bool) -> NativeProgram {
    let mut body = vec![0xbf8c_c07f, vop2(0x1a, 5, 0, 130)]; // wait for s[8:11] and keep the output address
    for index in 0..depth {
        let src = (index % 4) as u16;
        match label {
            "plain" => {
                body.push(vop2(0x25, 0, 0, src)); // v0 += scalar
                continue;
            }
            "constant" => body.push(vop1(1, 3, src)), // scalar value copied to a VGPR
            "varying" => body.push(vop2(0x25, 3, 0, src)), // scalar + thread-dependent value
            "mixed" if index + 1 == depth => body.push(vop2(0x25, 3, 0, src)),
            "mixed" => body.push(vop1(1, 3, src)),
            _ => unreachable!(),
        }
        body.push(vop1(2, 12, 259)); // s12 = first v3
        body.push(vop2(0x25, 0, 0, 12)); // v0 += s12
    }
    let mut job = build_compute(&body, [128, 1, 1], guest64);
    let n = job.code.len();
    let [store, fields] = buffer_store_dword(0, 8, 0);
    job.code[n - 12..n - 8].copy_from_slice(&(store | (1 << 12)).to_le_bytes());
    job.code[n - 8..n - 4].copy_from_slice(&(fields | 5).to_le_bytes());
    job
}

#[test]
#[ignore = "translation cost and generated code, run alone"]
fn first_lane_translation_cost() {
    use std::hint::black_box;
    let base = std::env::var_os("COST_EXPORT").map(std::path::PathBuf::from);
    let mut jobs = Vec::new();
    for (guest64, host) in [(false, 32), (true, 32), (true, 64)] {
        for label in ["plain", "constant", "varying", "mixed"] {
            for depth in [1, 16, 64] {
                let title = format!("{label}-{depth}-{}-{host}", if guest64 {64} else {32});
                jobs.push((title, first_lane_job(label, depth, guest64), host, depth));
            }
        }
    }
    if std::env::var_os("COST_REVERSE").is_some() {
        jobs.reverse();
    }
    for (title, job, host, depth) in jobs {
        emit::set_host_max_wave(host);
        let reference = translate_fixture(&job, &[]);
        if let Some(path) = &base {
            std::fs::write(path.join(format!("{title}.dxil")), &reference.dxil).unwrap();
        }
        let times = match depth { 1 => 96, 16 => 32, _ => 12 };
        for _ in 0..3 {
            assert_eq!(translate_fixture(&job, &[]).dxil, reference.dxil);
        }
        let mut bytes = 0;
        let start = Instant::now();
        for _ in 0..times {
            bytes += black_box(translate_fixture(black_box(&job), &[])).dxil.len();
        }
        let elapsed = start.elapsed().as_nanos();
        assert_eq!(bytes, times * reference.dxil.len());
        println!("\nTIMES\t{title}\t{times}\t{elapsed}\t{}\t{}", reference.dxil.len(), blake3::hash(&reference.dxil));
    }
}
