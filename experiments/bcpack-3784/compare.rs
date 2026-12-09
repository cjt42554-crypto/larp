#![allow(dead_code)]

#[path = "pr1859/bcpack_bc2_tables.rs"]
mod bc2_tables;
#[path = "main/bcpack.rs"]
mod main_decoder;
#[path = "pr1859/bcpack.rs"]
mod pr1859;
#[allow(unused_imports)]
#[path = "pr3784/bcpack.rs"]
mod pr3784;

use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;
use std::collections::BTreeSet;
use std::fmt::Display;

#[derive(Clone, Copy, Default)]
struct Allocations {
    calls: usize,
    bytes: usize,
}

thread_local! {
    static COUNTS: Cell<Allocations> = const { Cell::new(Allocations { calls: 0, bytes: 0 }) };
}

struct CountingAllocator;

// The const thread-local counter requires no heap allocation. Every request
// delegates unchanged to the system allocator.
unsafe impl GlobalAlloc for CountingAllocator {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        count(layout.size());
        unsafe { System.alloc(layout) }
    }

    unsafe fn alloc_zeroed(&self, layout: Layout) -> *mut u8 {
        count(layout.size());
        unsafe { System.alloc_zeroed(layout) }
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        count(new_size);
        unsafe { System.realloc(ptr, layout, new_size) }
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        unsafe { System.dealloc(ptr, layout) }
    }
}

#[global_allocator]
static ALLOCATOR: CountingAllocator = CountingAllocator;

fn count(bytes: usize) {
    let _ = COUNTS.try_with(|slot| {
        let old = slot.get();
        slot.set(Allocations {
            calls: old.calls + 1,
            bytes: old.bytes + bytes,
        });
    });
}

struct Case {
    name: &'static str,
    packed: &'static str,
    size: usize,
    hash: u64,
}

const GOLDENS: [&[Case]; 7] = [
    include!("darner/bc1.rs"),
    include!("darner/bc2.rs"),
    include!("darner/bc3.rs"),
    include!("darner/bc4.rs"),
    include!("darner/bc5.rs"),
    include!("darner/bc6.rs"),
    include!("darner/bc7.rs"),
];
const FORMATS: [&str; 7] = ["BC1", "BC2", "BC3", "BC4", "BC5", "BC6H", "BC7"];

fn unhex(text: &str) -> Vec<u8> {
    assert_eq!(text.len() % 2, 0);
    text.as_bytes()
        .chunks_exact(2)
        .map(|pair| u8::from_str_radix(std::str::from_utf8(pair).unwrap(), 16).unwrap())
        .collect()
}

fn fnv(bytes: &[u8]) -> u64 {
    bytes.iter().fold(0xcbf2_9ce4_8422_2325, |h, &b| {
        (h ^ u64::from(b)).wrapping_mul(0x100_0000_01b3)
    })
}

fn measure<E>(
    mut decode: impl FnMut(u8, &[u8], &mut [u8]) -> Result<(), E>,
    bc: u8,
    packed: &[u8],
    out: &mut [u8],
    hash: u64,
    repeats: usize,
) -> Allocations
where
    E: Display,
{
    COUNTS.with(|slot| slot.set(Allocations::default()));
    for _ in 0..repeats {
        out.fill(0xa5);
        decode(bc, packed, out).unwrap_or_else(|error| panic!("Repeat decode failed with {error}"));
        assert_eq!(fnv(out), hash);
    }
    COUNTS.with(Cell::get)
}

fn compare<E, D>(run: &str, decoder: &str, mut decode: D)
where
    E: Display,
    D: FnMut(u8, &[u8], &mut [u8]) -> Result<(), E>,
{
    for (index, cases) in GOLDENS.iter().enumerate() {
        let bc = (index + 1) as u8;
        let format = FORMATS[index];
        let mut seen = BTreeSet::new();
        let mut totals = [0; 3];
        let mut unique = [0; 3];
        let mut warm_allocating = 0;
        for case in *cases {
            let src = unhex(case.packed);
            let mut out = vec![0xa5; case.size];
            let status = match decode(bc, &src, &mut out) {
                Ok(()) if fnv(&out) == case.hash => {
                    let warm = measure(&mut decode, bc, &src, &mut out, case.hash, 1);
                    warm_allocating += usize::from(warm.calls > 0);
                    0
                }
                Err(_) => 1,
                Ok(()) => {
                    eprintln!("{run} {decoder} {format} {} hash mismatch", case.name);
                    2
                }
            };
            totals[status] += 1;
            unique[status] += usize::from(seen.insert((case.packed, case.size)));
        }
        let [passed, refused, wrong] = totals;
        let [unique_passed, unique_refused, unique_wrong] = unique;
        println!(
            "hashes\t{run}\t{decoder}\t{format}\t{rows}\t{passed}\t{refused}\t{wrong}\t{unique_passed}\t{unique_refused}\t{unique_wrong}\t{warm_allocating}",
            rows = cases.len()
        );
    }

    for line in include_str!("pr1859/bcpack.txt").lines() {
        if line.starts_with('#') || line.is_empty() {
            continue;
        }
        let mut fields = line.split_whitespace();
        let bc: u8 = fields.next().unwrap().parse().unwrap();
        let format = FORMATS[usize::from(bc - 1)];
        let name = fields.next().unwrap();
        let packed = unhex(fields.next().unwrap());
        let expected = unhex(fields.next().unwrap());
        assert!(fields.next().is_none());
        let mut out = vec![0xa5; expected.len()];
        let status = match decode(bc, &packed, &mut out) {
            Ok(()) if out == expected => "pass",
            Ok(()) => "mismatch",
            Err(_) => "refused",
        };
        println!(
            "bytes\t{run}\t{decoder}\t{format}\t{name}\t{size}\t{status}",
            size = out.len()
        );
    }

    for (index, name) in [(5, "bc6-gdk-roundtrip-21"), (6, "bc7-gdk-roundtrip-21")] {
        let bc = (index + 1) as u8;
        let format = FORMATS[index];
        let case = GOLDENS[index]
            .iter()
            .find(|case| case.name == name)
            .unwrap();
        let packed = unhex(case.packed);
        let mut out = vec![0xa5; case.size];
        measure(&mut decode, bc, &packed, &mut out, case.hash, 3);
        let repeats = 12;
        let n = measure(&mut decode, bc, &packed, &mut out, case.hash, repeats);
        println!(
            "allocations\t{run}\t{decoder}\t{format}\t{name}\t{size}\t{repeats}\t{calls}\t{bytes}",
            size = case.size,
            calls = n.calls,
            bytes = n.bytes,
        );
    }
}

fn main() {
    let run = std::env::args().nth(1).expect("Supply the CPU run label");
    let avx2 = std::is_x86_feature_detected!("avx2");
    let bmi1 = std::is_x86_feature_detected!("bmi1");
    let popcnt = std::is_x86_feature_detected!("popcnt");
    let lzcnt = std::is_x86_feature_detected!("lzcnt");
    println!("features\t{run}\t{avx2}\t{bmi1}\t{popcnt}\t{lzcnt}");
    match run.as_str() {
        "qemu-avx2-on" => assert!(avx2 && bmi1 && popcnt && lzcnt),
        "qemu-avx2-off" => assert!(!avx2 && bmi1 && popcnt && lzcnt),
        "native" => (),
        _ => panic!("Unexpected CPU run label {run}"),
    }

    let original = main_decoder::Tables::builtin().unwrap();
    let in_tree = pr1859::Tables::builtin().unwrap();
    let wrapper = pr3784::Tables::builtin().unwrap();
    let combined = fast_bcpack::Tables::parse(include_bytes!("main/bcpack-tables.bin"))
        .and_then(|tables| tables.with_bc2(&bc2_tables::RANK, &bc2_tables::DICTIONARY))
        .unwrap();
    compare(&run, "main-1243a7b", |bc, src, dst| {
        main_decoder::decode(bc, src, dst, &original)
    });
    compare(&run, "pr1859-1337c66", |bc, src, dst| {
        pr1859::decode(bc, src, dst, &in_tree)
    });
    compare(&run, "pr3784-6fc8cef", |bc, src, dst| {
        pr3784::decode(bc, src, dst, &wrapper)
    });
    compare(&run, "fast-bcpack-0.1.2-with-bc2", |bc, src, dst| {
        fast_bcpack::decode(bc, src, dst, &combined)
    });
}
