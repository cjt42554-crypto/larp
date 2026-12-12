#[cfg(not(test))]
use std::{hint::black_box, time::Instant};

const PAGE: usize = 64 * 1024;

#[cfg(test)]
mod watch {
    pub(super) const PAGE: usize = super::PAGE;
}

include!("generated.rs");

#[cfg(test)]
fn render_bounds(bounds: &[usize]) -> String {
    bounds.iter().map(usize::to_string).collect::<Vec<_>>().join(",")
}

fn disjoint(count: usize, reads: usize, writes: usize) -> Vec<Summary> {
    (0..count)
        .map(|list| {
            let base = list * PAGE * 256;
            let reads = (0..reads)
                .map(|i| {
                    let from = base + 2 * i * PAGE;
                    (0, from, from + PAGE, 3)
                })
                .collect();
            let writes = (0..writes)
                .map(|i| {
                    let from = base + (128 + 2 * i) * PAGE;
                    (list + 1, from, from + PAGE)
                })
                .collect();
            Summary { weight: 32, reads, writes, ..Summary::default() }
        })
        .collect()
}

#[cfg(test)]
thread_local! {
    static COUNTS: std::cell::Cell<(usize, usize)> = const { std::cell::Cell::new((0, 0)) };
}

#[cfg(test)]
fn record_prefix_merge() {
    COUNTS.with(|counts| {
        let (merges, attempts) = counts.get();
        counts.set((merges + 1, attempts));
    });
}

#[cfg(test)]
fn record_cut_attempt() {
    COUNTS.with(|counts| {
        let (merges, attempts) = counts.get();
        counts.set((merges, attempts + 1));
    });
}

#[cfg(test)]
fn verify(
    scenario: &str,
    sums: &[Summary],
    bounds: &[usize],
    old_counts: (usize, usize),
    proposed_counts: (usize, usize),
) {
    COUNTS.with(|counts| counts.set((0, 0)));
    let old_bounds = baseline::plan_bounds(sums);
    assert_eq!(old_bounds, bounds, "{scenario} baseline");
    assert_eq!(COUNTS.with(|counts| counts.replace((0, 0))), old_counts, "{scenario} baseline");
    let new_bounds = proposed::plan_bounds(sums);
    assert_eq!(new_bounds, bounds, "{scenario} proposal");
    assert_eq!(COUNTS.with(|counts| counts.get()), proposed_counts, "{scenario} proposal");
    let old_bounds = render_bounds(&old_bounds);
    let new_bounds = render_bounds(&new_bounds);
    println!("\nBOUNDARY\t{scenario}\t{old_bounds}\t{new_bounds}\t{}\t{}\t{}\t{}", old_counts.0, proposed_counts.0, old_counts.1, proposed_counts.1);
}

#[cfg(test)]
#[test]
fn exact_bounds_and_cut_attempt_controls() {
    verify("empty", &[], &[0, 0], (0, 0), (0, 0));
    verify("one list", &disjoint(1, 24, 4), &[0, 1], (0, 0), (0, 0));
    verify("below threshold", &disjoint(2, 24, 4), &[0, 2], (0, 0), (0, 0));
    verify("accepted first try", &disjoint(12, 24, 4), &[0, 6, 12], (11, 1), (6, 1));

    let mut rejected_once = disjoint(12, 24, 4);
    rejected_once[6].run = true;
    verify("accepted second try", &rejected_once, &[0, 7, 12], (11, 2), (7, 2));

    let mut rejects_all = disjoint(4, 24, 4);
    let (_, from, to, _) = rejects_all[0].reads[0];
    rejects_all[3].title_writes.push((from, to));
    verify("all available cuts rejected below MAX_TRIES", &rejects_all, &[0, 4], (3, 2), (3, 2));

    let mut capped = disjoint(16, 24, 4);
    capped[11].run = true;
    verify("MAX_TRIES exhausted before otherwise safe cut", &capped, &[0, 16], (11, 4), (11, 4));
    capped[11].run = false;
    capped[10].run = true;
    verify("accepted fourth try", &capped, &[0, 11, 16], (15, 4), (11, 4));

    let mut last = disjoint(8, 24, 4);
    last[6].run = true;
    verify("accepted last available cut", &last, &[0, 7, 8], (7, 4), (7, 4));
}

#[cfg(test)]
#[test]
fn boundaries_match_for_mixed_summaries() {
    let mut state = 43_u64;
    let mut sample = |limit: usize| {
        state = state.wrapping_mul(6364136223846793005).wrapping_add(1);
        ((state >> 32) as usize) % limit
    };
    let mut split = 0;
    let mut unsplit = 0;
    for case in 0..1024 {
        let count = sample(50);
        let mut sums = Vec::with_capacity(count);
        for _ in 0..count {
            let mut s = Summary {
                weight: sample(100) as u64,
                run: sample(8 + 8 * (case % 8)) == 0,
                ..Summary::default()
            };
            for _ in 0..sample(8) {
                let from = sample(128) * PAGE;
                let kind = sample(4) as u8;
                let owner = if kind == 0 { 1 + sample(16) } else { 0 };
                s.reads.push((owner, from, from + PAGE * (1 + sample(4)), kind));
                if kind == 0 && sample(4) == 0 {
                    s.non_carded_refreshes.push(owner);
                }
            }
            for _ in 0..sample(4) {
                let from = sample(128) * PAGE;
                s.writes.push((sample(16), from, from + PAGE * (1 + sample(4))));
            }
            for _ in 0..sample(2) {
                let from = sample(128) * PAGE;
                s.title_writes.push((from, from + PAGE));
            }
            sums.push(s);
        }
        let original = baseline::plan_bounds(&sums);
        let candidate = proposed::plan_bounds(&sums);
        assert_eq!(original, candidate, "case {case}");
        println!("\nGENERATED\t{case}\t{count}\t{}\t{}", render_bounds(&original), render_bounds(&candidate));
        if original.len() > 2 {
            split += 1;
        } else {
            unsplit += 1;
        }
    }
    assert!(split > 0 && unsplit > 0);
    println!("\nMIXED\t1024\t{split}\t{unsplit}\t{}", split + unsplit);
}

#[cfg(not(test))]
type Planner = fn(&[Summary]) -> Vec<usize>;

#[cfg(not(test))]
fn batch(plan: Planner, sums: &[Summary], iterations: usize) -> f64 {
    let now = Instant::now();
    for _ in 0..iterations {
        black_box(black_box(plan)(black_box(sums)));
    }
    now.elapsed().as_nanos() as f64 / iterations as f64 / 1000.0
}

#[cfg(not(test))]
fn compare(label: &str, sums: &[Summary], iterations: usize) {
    assert_eq!(baseline::plan_bounds(sums), proposed::plan_bounds(sums));
    let mut old = [0.0; 9];
    let mut new = [0.0; 9];
    batch(baseline::plan_bounds, sums, 2);
    batch(proposed::plan_bounds, sums, 2);
    for pair in 0..old.len() {
        if pair % 2 == 0 {
            old[pair] = batch(baseline::plan_bounds, sums, iterations);
            new[pair] = batch(proposed::plan_bounds, sums, iterations);
        } else {
            new[pair] = batch(proposed::plan_bounds, sums, iterations);
            old[pair] = batch(baseline::plan_bounds, sums, iterations);
        }
    }
    old.sort_by(f64::total_cmp);
    new.sort_by(f64::total_cmp);
    let change = 100.0 * (new[4] / old[4] - 1.0);
    println!("{label}\t{}\t24\t4\t{iterations}\t{}\t{:.3}\t{:.3}\t{change:.1}", sums.len(), old.len(), old[4], new[4]);
}

#[cfg(not(test))]
fn main() {
    println!("case\tlists\treads_per_list\twrites_per_list\tplans_per_sample\tpairs\tbaseline_median_us\tcandidate_median_us\tcandidate_change_pct");
    compare("independent_12", &disjoint(12, 24, 4), 300);
    compare("independent_48", &disjoint(48, 24, 4), 120);
    let mut rejected_once = disjoint(12, 24, 4);
    rejected_once[6].run = true;
    compare("first_rejected_then_accepted", &rejected_once, 300);
    let mut capped = disjoint(48, 24, 4);
    capped[27].run = true;
    compare("max_tries_rejected", &capped, 120);
    let mut rejects_all = disjoint(4, 24, 4);
    let (_, from, to, _) = rejects_all[0].reads[0];
    rejects_all[3].title_writes.push((from, to));
    compare("all_available_cuts_rejected", &rejects_all, 800);
}
