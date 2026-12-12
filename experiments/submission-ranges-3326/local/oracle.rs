use super::*;

fn bitmap_union(pairs: impl Iterator<Item = (usize, usize)>) -> Vec<(usize, usize)> {
    let mut occupied = [false; 64];
    for (a, b) in pairs.filter(|&(a, b)| a < b) {
        occupied[a..b].fill(true);
    }
    let mut first = None;
    let mut result = Vec::new();
    for (i, set) in occupied.into_iter().chain([false]).enumerate() {
        if set {
            first.get_or_insert(i);
        } else if let Some(start) = first.take() {
            result.push((start, i));
        }
    }
    result
}

fn bitmap_prefix(sums: &[Summary], j: usize) -> Attempt {
    let prefix = &sums[..j];
    let mut raw_by_owner = std::collections::BTreeMap::<usize, Vec<_>>::new();
    let mut non_carded = Vec::new();
    for s in prefix {
        for &(owner, a, b) in &s.writes {
            raw_by_owner.entry(owner).or_default().push((a, b));
        }
        for &id in &s.non_carded_refreshes {
            if !non_carded.contains(&id) {
                non_carded.push(id);
            }
        }
    }
    Attempt {
        cut: j,
        written: bitmap_union(prefix.iter().flat_map(|s| s.writes.iter().map(|&(_, a, b)| (a, b)))),
        by_copy: raw_by_owner.into_iter().flat_map(|(owner, ranges)| {
            bitmap_union(ranges.into_iter()).into_iter().map(move |(a, b)| (owner, a, b))
        }).collect(),
        read: bitmap_union(prefix.iter().flat_map(|s| s.reads.iter().map(|&(_, a, b, _)| (a, b)))),
        non_carded,
    }
}

fn assert_oracle(case: &str, mut sums: Vec<Summary>, cuts: &[usize]) {
    // Keep suffix writes present at every checkpoint so both conditional variants build reads.
    sums.push(Summary { title_writes: vec![(61, 62)], ..Summary::default() });
    let expected: Vec<_> = cuts.iter().map(|&j| bitmap_prefix(&sums, j)).collect();
    for (name, replay) in [
        ("upstream", upstream::replay as fn(&[Summary], &[usize])),
        ("conditional", conditional::replay),
        ("in-place", inplace::replay),
    ] {
        replay(&sums, cuts);
        let observed = ATTEMPTS.with_borrow_mut(std::mem::take);
        assert_eq!(observed, expected, "{case} {name}");
    }
}

#[test]
fn keeps_distinct_owners_and_readback_zero() {
    let mut sums = weights(3);
    sums[0].writes = vec![(0, 4, 12), (7, 1, 4), (9, 3, 10), (7, 4, 8)];
    sums[1].writes = vec![(9, 3, 14), (7, 5, 8), (0, 13, 20)];
    sums[2].writes = vec![(2, 10, 16), (9, 13, 14), (7, 14, 20), (0, 12, 13)];
    assert_oracle("distinct owners", sums, &[1, 2, 3]);
}

#[test]
fn coalesces_adjacent_address_intervals() {
    let mut sums = weights(2);
    sums[0].reads = vec![(0, 20, 32, K_FILL), (0, 7, 12, K_HOST)];
    sums[1].reads = vec![(0, 12, 20, K_COPY), (42, 0, 7, K_REFRESH)];
    sums[0].writes = vec![(7, 20, 32)];
    sums[1].writes = vec![(8, 12, 20), (6, 7, 10)];
    assert_oracle("adjacent address", sums, &[1, 2]);
}

#[test]
fn coalesces_adjacent_intervals_per_owner() {
    let mut sums = weights(2);
    sums[0].writes = vec![(9, 5, 13), (19, 20, 24)];
    sums[1].writes = vec![(9, 13, 15), (19, 12, 20)];
    assert_oracle("adjacent same owner", sums, &[1, 2]);
}

#[test]
fn keeps_longer_overlap_with_identical_start() {
    let mut sums = weights(2);
    sums[0].reads = vec![(2, 7, 11, K_REFRESH), (0, 7, 9, K_HOST), (0, 9, 13, K_FILL)];
    sums[1].reads = vec![(0, 8, 22, K_FILL)];
    sums[0].writes = vec![(3, 7, 9), (3, 7, 19)];
    sums[1].writes = vec![(3, 7, 23), (3, 10, 12)];
    assert_oracle("retained element grows", sums, &[1, 2]);
}

#[test]
fn drops_empty_and_reversed_intervals() {
    let mut sums = weights(2);
    sums[0].writes = vec![(5, 15, 15), (0, 11, 8), (8, 24, 27)];
    sums[1].writes = vec![(8, 27, 27), (5, 19, 7), (0, 1, 5)];
    sums[0].reads = vec![(0, 8, 8, K_HOST), (0, 3, 0, K_FILL)];
    assert_oracle("invalid intervals", sums, &[1, 2]);
}

#[test]
fn shuffled_dense_chunks_match_bitmap_oracle() {
    let mut state = 71_u64;
    let mut sample = |n: usize| {
        state = state.wrapping_mul(2862933555777941757).wrapping_add(3037000493);
        ((state >> 35) as usize) % n
    };
    for i in 0..512 {
        let mut sums = weights(12);
        for s in &mut sums {
            for _ in 0..(sample(7) + 1) {
                s.writes.push((sample(8), sample(64), sample(64)));
                s.reads.push((sample(8), sample(64), sample(64), sample(4) as u8));
                s.non_carded_refreshes.push(sample(12));
            }
            match i % 3 {
                0 => { s.writes.sort_unstable(); s.reads.sort_unstable(); }
                1 => { s.writes.sort_unstable_by(|a, b| b.cmp(a)); s.reads.sort_unstable_by(|a, b| b.cmp(a)); }
                _ => {}
            }
        }
        assert_oracle(&format!("bitmap sample {i}"), sums, &[1, 4, 6, 9, 12]);
    }
    println!("512 bitmap cases, 2560 checkpoints per planner");
}
