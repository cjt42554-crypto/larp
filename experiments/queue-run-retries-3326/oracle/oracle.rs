use super::*;

fn intersects(a: (usize, usize), b: (usize, usize)) -> bool {
    a.0.max(b.0) < a.1.min(b.1)
}

fn reads_hit(prefix: &[Summary], query: (usize, usize)) -> bool {
    prefix.iter().flat_map(|s| &s.reads).any(|&(_, from, to, _)| intersects((from, to), query))
}

pub(super) fn compare_queries(case: &str, sums: &[Summary], j: usize, baseline: &[(usize, usize)], candidate: &[(usize, usize)]) -> usize {
    let mut count = 0;
    for &(from, to) in sums[j..].iter().flat_map(|s| &s.title_writes) {
        let expected = reads_hit(&sums[..j], (from, to));
        assert_eq!(touches(baseline, from, to), expected, "{case} baseline query [{from}, {to}) at {j}");
        assert_eq!(touches(candidate, from, to), expected, "{case} envelope query [{from}, {to}) at {j}");
        count += 1;
    }
    count
}

pub(super) fn cut_safety(sums: &[Summary], j: usize) -> bool {
    let (prefix, rest) = sums.split_at(j);
    if rest.iter().any(|s| s.run) {
        return false;
    }
    if rest.iter().flat_map(|s| &s.non_carded_refreshes).any(|owner| prefix.iter().any(|s| s.non_carded_refreshes.contains(owner))) {
        return false;
    }
    if rest.iter().flat_map(|s| &s.title_writes).any(|&q| reads_hit(prefix, q)) {
        return false;
    }

    let mut envelopes = std::collections::BTreeMap::<usize, (usize, usize, usize)>::new();
    let writes = || prefix.iter().flat_map(|s| &s.writes);
    for &(owner, a, b, kind) in rest.iter().flat_map(|s| &s.reads) {
        if kind == K_REFRESH {
            let entry = envelopes.entry(owner).or_insert((a, b, 0));
            *entry = (entry.0.min(a), entry.1.max(b), entry.2 + 1);
        } else if writes().any(|&(_, from, to)| intersects((a, b), (from, to))) {
            return false;
        }
    }
    !envelopes.into_iter().any(|(owner, (a, b, count))| {
        writes().any(|&(writer, from, to)| {
            intersects((a, b), (from, to)) && (writer != owner || (owner != 0 && count > 1))
        })
    })
}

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

fn bitmap_prefix(sums: &[Summary], previous: usize, j: usize) -> Attempt {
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
        safe: cut_safety(sums, j),
        prefix_end: j,
        merged: Some((previous, j)),
        written: bitmap_union(prefix.iter().flat_map(|s| s.writes.iter().map(|&(_, a, b)| (a, b)))),
        by_copy: raw_by_owner.into_iter().flat_map(|(owner, ranges)| {
            bitmap_union(ranges.into_iter()).into_iter().map(move |(a, b)| (owner, a, b))
        }).collect(),
        read: bitmap_union(prefix.iter().flat_map(|s| s.reads.iter().map(|&(_, a, b, _)| (a, b)))),
        non_carded,
    }
}

fn assert_oracle(case: &str, mut sums: Vec<Summary>, cuts: &[usize]) {
    // Keep suffix writes present and omit Run steps in the forced replay.
    sums.push(Summary { title_writes: vec![(61, 62)], ..Summary::default() });
    let expected: Vec<_> = cuts.iter().scan(0, |previous, &j| {
        let snapshot = bitmap_prefix(&sums, *previous, j);
        *previous = j;
        Some(snapshot)
    }).collect();
    baseline::replay(&sums, cuts);
    let old = ATTEMPTS.with_borrow_mut(std::mem::take);
    assert_eq!(old, expected, "{case} baseline bitmap prefix");
    let baseline = (cuts.to_vec(), old);
    for (arm, replay) in [
        ("envelope", envelope::replay as fn(&[Summary], &[usize])),
        ("deferred", deferred::replay),
        ("combined", combined::replay),
    ] {
        replay(&sums, cuts);
        let new = ATTEMPTS.with_borrow_mut(std::mem::take);
        compare(&format!("{case} {arm}"), &sums, false, &baseline, &(cuts.to_vec(), new));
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
    println!("BITMAP\t512\t2560");
}
