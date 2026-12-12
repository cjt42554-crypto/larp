//! Feed authored timestamps through the Rust ledger and runtime formatter.

mod batch;

use batch::{Batch, Ledger, Queue, WindowText};
use std::num::NonZeroU64;

fn emit(run: &mut Ledger) {
    run.windows += 1;
    println!(
        "{}",
        WindowText {
            program: "0aa7934094794dbf",
            window: run.windows,
            totals: run.totals,
            rows: &run.rows,
        }
    );
    run.rows.clear();
}

fn main() -> Result<(), &'static str> {
    let variant = std::env::args().nth(1).unwrap_or_else(|| "a".into());
    let ticks = match variant.as_str() {
        "a" => [125, 129, 131, 139],
        "b" => [125, 135, 140, 154],
        _ => return Err("use a or b"),
    };
    let mut run = Ledger::default();
    let mut graphics = Batch::default();
    let mut compute = Batch::default();
    graphics.reserve([8, 1, 1], true);
    graphics.reserve([8, 1, 1], true);
    compute.reserve([8, 1, 1], true);
    run.close(graphics.seal().unwrap());
    run.close(compute.seal().unwrap());
    emit(&mut run);
    assert!(graphics.land().is_some());
    run.land(
        Queue::Graphics,
        &graphics.groups,
        &ticks,
        NonZeroU64::new(1_000_000),
    );
    assert!(compute.land().is_some());
    run.land(
        Queue::Compute,
        &compute.groups,
        &[78, 80],
        NonZeroU64::new(2_000_000),
    );
    emit(&mut run);
    Ok(())
}
