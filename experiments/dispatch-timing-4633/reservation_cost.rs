//! Measure only the cost of acquiring an uncontended mutex for a reservation.

mod batch;

use batch::{Batch, PAIRS};
use std::{hint::black_box, sync::Mutex, time::Instant};

const CALLS: u32 = 1 << 18;

fn trial(locked: bool) -> f64 {
    let mut local = Batch::default();
    let shared = Mutex::new(Batch::default());
    local.reserve([1, 2, 3], true);
    local.reset();
    {
        let mut guard = shared.lock().unwrap();
        guard.reserve([1, 2, 3], true);
        guard.reset();
    }
    let start = Instant::now();
    for i in 0..CALLS {
        let groups = black_box([i + 1, 2, 3]);
        let result = if locked {
            let mut guard = shared.lock().unwrap();
            if i % PAIRS == 0 {
                guard.reset();
            }
            guard.reserve(groups, true)
        } else {
            if i % PAIRS == 0 {
                local.reset();
            }
            local.reserve(groups, true)
        };
        black_box(result);
    }
    start.elapsed().as_secs_f64() * 1e9 / f64::from(CALLS)
}

fn main() {
    println!("pair\tlocal_ns\tlocked_ns");
    for i in 0..16 {
        let (local, locked) = if i % 2 == 0 {
            (trial(false), trial(true))
        } else {
            let locked = trial(true);
            (trial(false), locked)
        };
        println!("{i}\t{local:.3}\t{locked:.3}");
    }
}
