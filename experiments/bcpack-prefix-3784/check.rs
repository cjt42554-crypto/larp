#![allow(dead_code)]

mod bcpack;
use bcpack as base;
#[allow(unused_imports)]
#[path = "head/bcpack.rs"]
mod head;

use fast_bcpack::format::Mode;

struct Case {
    name: &'static str,
    packed: &'static str,
    size: usize,
    hash: u64,
}

const CASES: [(Mode, &[Case]); 6] = [
    (Mode::Bc1, include!("darner/bc1.rs")),
    (Mode::Bc3, include!("darner/bc3.rs")),
    (Mode::Bc4, include!("darner/bc4.rs")),
    (Mode::Bc5, include!("darner/bc5.rs")),
    (Mode::Bc6h, include!("darner/bc6.rs")),
    (Mode::Bc7, include!("darner/bc7.rs")),
];

fn fnv(bytes: &[u8]) -> u64 {
    bytes.iter().fold(0xcbf2_9ce4_8422_2325, |h, &b| {
        (h ^ u64::from(b)).wrapping_mul(0x100_0000_01b3)
    })
}

fn unhex(text: &str) -> Vec<u8> {
    assert_eq!(text.len() % 2, 0);
    text.as_bytes()
        .chunks_exact(2)
        .map(|pair| u8::from_str_radix(std::str::from_utf8(pair).unwrap(), 16).unwrap())
        .collect()
}

#[derive(Debug, PartialEq, Eq)]
enum Outcome {
    UnchangedError,
    PartialError,
    DifferentOutput,
    Match,
}

impl Outcome {
    fn label(&self) -> &'static str {
        match self {
            Self::UnchangedError => "unchanged_error",
            Self::PartialError => "changed_error",
            Self::DifferentOutput => "different_output",
            Self::Match => "gdk_match",
        }
    }
}

fn check<E>(
    decode: impl FnOnce(&mut [u8]) -> Result<(), E>,
    want: Option<&[u8]>,
    size: usize,
    seed: u8,
) -> Outcome {
    let sentinel: Vec<u8> = (0..size).map(|i| seed.wrapping_add(i as u8)).collect();
    let mut out = sentinel.clone();
    match decode(&mut out) {
        Ok(()) if want.is_some_and(|want| want == out) => Outcome::Match,
        Ok(()) => Outcome::DifferentOutput,
        Err(_) if out == sentinel => Outcome::UnchangedError,
        Err(_) => Outcome::PartialError,
    }
}

fn main() {
    let run = std::env::args().nth(1).unwrap();
    let avx2 = is_x86_feature_detected!("avx2");
    assert_eq!(avx2, run != "qemu-scalar");
    if avx2 {
        assert!(is_x86_feature_detected!("bmi1"));
        assert!(is_x86_feature_detected!("popcnt"));
        assert!(is_x86_feature_detected!("lzcnt"));
    }
    let base_tables = base::Tables::builtin().unwrap();
    let head_tables = head::Tables::builtin().unwrap();
    let tables = fast_bcpack::Tables::parse(include_bytes!("head/bcpack-tables.bin")).unwrap();
    let version = if cfg!(patched) { "patched" } else { "original" };

    println!("run	avx2	version	format	blocks	row	case	input	base	head	strict");
    for (mode, cases) in CASES {
        let bc = mode.codec() >> 2;
        for (index, case) in cases.iter().enumerate() {
            let packed = unhex(case.packed);
            let blocks = case.size / mode.block_bytes();
            let reference = fast_bcpack::decode_chunk(mode, &packed, blocks, &tables)
                .unwrap_or_else(|err| panic!("{}: {err}", case.name));
            assert_eq!(reference.blocks.len(), case.size, "{}", case.name);
            assert_eq!(fnv(&reference.blocks), case.hash, "{}", case.name);
            let prefix = &packed[..reference.consumed];
            for (kind, bytes, valid, strict_valid) in [
                ("original", packed.clone(), true, true),
                ("zero_pad_8", [prefix, &[0; 8]].concat(), true, true),
                ("nonzero_pad_1", [prefix, &[0xa5]].concat(), true, false),
                (
                    "mixed_pad_31",
                    [
                        prefix,
                        &(0..31).map(|i| ((i % 3) * 127) as u8).collect::<Vec<_>>(),
                    ]
                    .concat(),
                    true,
                    false,
                ),
                (
                    "nonzero_pad_257",
                    [prefix, &[0xff; 257]].concat(),
                    true,
                    false,
                ),
                ("short_header", prefix[..1].to_vec(), false, false),
                (
                    "half_stream",
                    prefix[..prefix.len() / 2].to_vec(),
                    false,
                    false,
                ),
                (
                    "missing_last",
                    prefix[..prefix.len() - 1].to_vec(),
                    false,
                    false,
                ),
            ] {
                let want = valid.then_some(reference.blocks.as_slice());
                let before = check(
                    |out| base::decode(bc, &bytes, out, &base_tables),
                    want,
                    case.size,
                    0x39,
                );
                let after = check(
                    |out| head::decode(bc, &bytes, out, &head_tables),
                    want,
                    case.size,
                    0x83,
                );
                let strict = check(
                    |out| fast_bcpack::decode(bc, &bytes, out, &tables),
                    want,
                    case.size,
                    0xfb,
                );
                let strict_expected = if strict_valid {
                    Outcome::Match
                } else {
                    Outcome::UnchangedError
                };
                let after_expected = if (valid && cfg!(patched)) || strict_valid {
                    Outcome::Match
                } else {
                    Outcome::UnchangedError
                };
                assert_eq!(strict, strict_expected, "{} {kind} strict", case.name);
                assert_eq!(after, after_expected, "{} {kind} head", case.name);
                println!(
                    "{run}\t{avx2}\t{version}\t{}\t{blocks}\t{index}\t{}\t{kind}\t{}\t{}\t{}",
                    mode.name(),
                    case.name,
                    before.label(),
                    after.label(),
                    strict.label()
                );
            }
        }
    }
}
