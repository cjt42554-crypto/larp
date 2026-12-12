/// All three modes share machine code. Select a treatment before starting
/// the stopwatch and check the resulting DXIL against the standalone builds.
#[test]
#[ignore = "paired synthetic translation timings"]
fn local_mode_cost() {
    use std::io::Write;
    use std::{hint::black_box, time::Instant};
    let input = std::fs::read_to_string(std::env::var_os("PROBE_FIXTURES").unwrap()).unwrap();
    let out = std::path::PathBuf::from(std::env::var_os("PROBE_RESULTS").unwrap());
    let mut timing =
        std::io::BufWriter::new(std::fs::File::create_new(out.join("times.tsv")).unwrap());
    let mut hashes =
        std::io::BufWriter::new(std::fs::File::create_new(out.join("hashes.tsv")).unwrap());
    let order = [
        [0, 1, 2],
        [1, 2, 0],
        [2, 0, 1],
        [0, 2, 1],
        [2, 1, 0],
        [1, 0, 2],
    ];
    let round: usize = std::env::var("PROBE_ROUND").unwrap().parse().unwrap();
    const REPS: usize = 5;
    let mut list: Vec<_> = input.lines().skip(1).enumerate().collect();
    if round % 2 == 1 {
        list.reverse();
    }
    let mut count = 0;
    for (id, line) in list {
        let row: Vec<_> = line.split('\t').collect();
        let cap = row[2].parse().unwrap();
        let dims = row[3]
            .split('x')
            .map(|x| x.parse().unwrap())
            .collect::<Vec<_>>()
            .try_into()
            .unwrap();
        let code = lane_words(row[4])
            .into_iter()
            .flat_map(u32::to_le_bytes)
            .collect();
        let program = lane_native(code, dims, row[1] == "64");
        let mut length = [0; 3];
        write!(hashes, "{id}").unwrap();
        for (mode, n) in length.iter_mut().enumerate() {
            lower::TEST_BROADCAST_MODE.set(mode);
            lower::TEST_BROADCAST_USED.set(false);
            let shader = lane_emit(&program, cap).unwrap();
            *n = shader.dxil.len();
            write!(
                hashes,
                "\t{}\t{}",
                blake3::hash(&shader.dxil),
                u8::from(lower::TEST_BROADCAST_USED.get())
            )
            .unwrap();
        }
        writeln!(hashes).unwrap();
        for j in 0..order.len() {
            let idx = (j + id + round) % order.len();
            let mut ns = [0; 3];
            for mode in order[idx] {
                lower::TEST_BROADCAST_MODE.set(mode);
                let mut bytes = 0;
                let start = Instant::now();
                for _ in 0..REPS {
                    let shader = lane_emit(black_box(&program), cap).unwrap();
                    bytes += black_box(shader).dxil.len();
                }
                ns[mode] = start.elapsed().as_nanos();
                assert_eq!(bytes, REPS * length[mode]);
            }
            writeln!(
                timing,
                "{id}\t{idx}\t{REPS}\t{}\t{}\t{}",
                ns[0], ns[1], ns[2]
            )
            .unwrap();
        }
        count += 1;
    }
    lower::TEST_BROADCAST_MODE.set(2);
    eprintln!("paired_cases={count}");
}
