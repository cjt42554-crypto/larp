#[path = "src/crates/larp-shader/tests/page_boundaries/page_boundary_input.rs"]
mod input;

fn v_move(dst: u32, src: u32) -> u32 {
    0x7e00_0200 | dst << 17 | src
}

fn vop2(op: u32, dst: u32, a: u32, b: u32) -> u32 {
    op << 25 | dst << 17 | b << 9 | a
}

fn main() -> std::io::Result<()> {
    let output = std::path::PathBuf::from(std::env::args_os().nth(1).unwrap());
    std::fs::create_dir_all(&output)?;
    let mut hashes = String::new();
    for (key, name) in ["first", "second", "overflow", "plain"].into_iter().enumerate() {
        let mut code = vec![
            v_move(0, 0), // destination address: s0:s1 plus 4 * group X
            v_move(1, 1),
            v_move(6, 4),
            vop2(0x1a, 6, 130, 6),
            vop2(0x25, 0, 256 + 6, 0),
            v_move(2, 2), // half factor in s2
            v_move(3, 3), // half addend in s3
            v_move(4, 128), // zero preserved scalar high word
        ];
        if name == "plain" {
            code.push(v_move(4, 2));
        } else {
            code.extend(std::iter::repeat_n(0xbf80_0000, key));
            code.extend([0x35 << 26 | 0x34b << 16 | 4, 258 | 258 << 9 | 259 << 18]);
        }
        code.extend([0xdc00_8000 | 0x1c << 18, 125 << 16 | 4 << 8]);
        code.push(0xbf81_0000);
        let bytes = input::boundary_container(&code, 7, (4 << 1) | (1 << 7), [1, 1, 1]);
        let path = output.join(format!("{name}.cdxil"));
        std::fs::write(path, &bytes)?;
        let hash = blake3::hash(&bytes).to_hex();
        hashes.push_str(&format!("{name}\t{}\n", &hash[..16]));
    }
    std::fs::write(output.join("hashes.tsv"), &hashes)?;
    print!("{hashes}");
    Ok(())
}
