mod watch {
    pub(super) const PAGE: usize = 64 * 1024;
}

include!("generated.rs");

type Planner = fn(&[Summary]) -> Vec<usize>;
const PAGE: usize = watch::PAGE;
const ARMS: [(&str, Planner, bool); 4] = [
    ("baseline", baseline::plan_bounds, false),
    ("envelope", envelope::plan_bounds, false),
    ("deferred", deferred::plan_bounds, true),
    ("combined", combined::plan_bounds, true),
];

#[cfg(test)]
#[derive(Debug, PartialEq, Eq)]
struct Attempt {
    cut: usize,
    safe: bool,
    prefix_end: usize,
    merged: Option<(usize, usize)>,
    written: Vec<(usize, usize)>,
    by_copy: Vec<(usize, usize, usize)>,
    read: Vec<(usize, usize)>,
    non_carded: Vec<usize>,
}

#[cfg(test)]
thread_local! {
    static ATTEMPTS: std::cell::RefCell<Vec<Attempt>> = const { std::cell::RefCell::new(Vec::new()) };
}

#[cfg(test)]
fn record_attempt(cut: usize, safe: bool, prefix_end: usize, merged: Option<(usize, usize)>, written: &[(usize, usize)], by_copy: &[(usize, usize, usize)], read: &[(usize, usize)], non_carded: &[usize]) {
    ATTEMPTS.with_borrow_mut(|log| log.push(Attempt {
        cut,
        safe,
        prefix_end,
        merged,
        written: written.to_vec(),
        by_copy: by_copy.to_vec(),
        read: read.to_vec(),
        non_carded: non_carded.to_vec(),
    }));
}

#[cfg(test)]
fn run(plan: Planner, sums: &[Summary]) -> (Vec<usize>, Vec<Attempt>) {
    let boundaries = plan(sums);
    let attempts = ATTEMPTS.with_borrow_mut(std::mem::take);
    (boundaries, attempts)
}

#[cfg(test)]
fn check(case: &str, sums: &[Summary], bounds: &[usize], attempts: &[usize]) {
    let old = run(baseline::plan_bounds, sums);
    assert_eq!(old.0, bounds, "{case} baseline bounds");
    assert_eq!(old.1.iter().map(|a| a.cut).collect::<Vec<_>>(), attempts, "{case} baseline attempts");
    for (arm, plan, skips_run) in ARMS {
        compare(&format!("{case} {arm}"), sums, skips_run, &old, &run(plan, sums));
    }
}

#[cfg(test)]
fn compare(case: &str, sums: &[Summary], skips_run: bool, old: &(Vec<usize>, Vec<Attempt>), new: &(Vec<usize>, Vec<Attempt>)) -> (usize, usize) {
    assert_eq!(old.0, new.0, "{case} bounds");
    assert_eq!(old.1.len(), new.1.len(), "{case} attempt count");
    let mut merged_end = 0;
    let mut skipped = 0;
    let mut queries = 0;
    let mut previous: Option<&Attempt> = None;
    for (baseline, candidate) in old.1.iter().zip(&new.1) {
        assert_eq!(baseline.cut, candidate.cut, "{case} attempted cut");
        let j = baseline.cut;
        let expected = oracle::cut_safety(sums, j);
        assert_eq!(baseline.safe, expected, "{case} baseline decision at {j}");
        assert_eq!(candidate.safe, expected, "{case} candidate decision at {j}");
        if skips_run && sums[j..].iter().any(|s| s.run) {
            assert_eq!(candidate.prefix_end, merged_end, "{case} skipped frontier at {j}");
            assert_eq!(candidate.merged, None, "{case} skipped work at {j}");
            if let Some(state) = previous {
                assert_eq!(state.written, candidate.written, "{case} skipped written at {j}");
                assert_eq!(state.by_copy, candidate.by_copy, "{case} skipped by_copy at {j}");
                assert_eq!(state.non_carded, candidate.non_carded, "{case} skipped non_carded at {j}");
                assert_eq!(state.read, candidate.read, "{case} skipped read at {j}");
            } else {
                assert!(candidate.written.is_empty() && candidate.by_copy.is_empty() && candidate.non_carded.is_empty() && candidate.read.is_empty(), "{case} initially skipped prefix at {j}");
            }
            skipped += 1;
            previous = Some(candidate);
            continue;
        }
        assert_eq!(candidate.merged, Some((merged_end, j)), "{case} materialized slice at {j}");
        assert_eq!(candidate.prefix_end, j, "{case} materialized frontier at {j}");
        merged_end = j;
        assert_eq!(baseline.written, candidate.written, "{case} written at {j}");
        assert_eq!(baseline.by_copy, candidate.by_copy, "{case} by_copy at {j}");
        assert_eq!(baseline.non_carded, candidate.non_carded, "{case} non_carded at {j}");
        for &(a, b) in &candidate.read {
            assert!(a < b && baseline.read.iter().any(|&(x, y)| x <= a && b <= y), "{case} read coverage at {j}");
        }
        queries += oracle::compare_queries(case, sums, j, &baseline.read, &candidate.read);
        previous = Some(candidate);
    }
    (skipped, queries)
}

#[cfg(test)]
fn weights(count: usize) -> Vec<Summary> {
    (0..count).map(|_| Summary { weight: 32, ..Summary::default() }).collect()
}

#[test]
fn missing_cut_targets_leave_the_terminal_boundary() {
    check("empty", &[], &[0, 0], &[]);
    check("below threshold", &weights(2), &[0, 2], &[]);
    let mut sums = weights(5);
    sums[4].weight = 1024;
    check("half-weight target only reached by the last list", &sums, &[0, 5], &[]);
}

#[test]
fn initial_prefix_includes_reads_from_before_target() {
    let mut sums = weights(4);
    sums[0].reads.push((0, PAGE, 2 * PAGE, K_FILL));
    sums[3].title_writes.push((PAGE, 2 * PAGE));
    check("copy hits early read", &sums, &[0, 4], &[2, 3]);
}

#[test]
fn fourth_attempt_recovers_three_skipped_prefix_slices() {
    let mut sums = weights(8);
    sums[6].run = true;
    sums[7].title_writes.push((2 * PAGE, 3 * PAGE));
    check("fourth cut succeeds", &sums, &[0, 7, 8], &[4, 5, 6, 7]);
    for reader in [0, 5, 6] {
        sums[reader].reads.push((0, 2 * PAGE, 3 * PAGE, K_COPY));
        check(&format!("deferred prefix conflict from list {reader}"), &sums, &[0, 8], &[4, 5, 6, 7]);
        sums[reader].reads.clear();
    }
}

#[test]
fn four_run_rejections_exhaust_the_attempt_budget() {
    let mut sums = weights(10);
    sums[8].run = true;
    check("four Run rejections", &sums, &[0, 10], &[5, 6, 7, 8]);
}

#[test]
fn retry_includes_previously_rejected_list_and_its_writes() {
    let mut sums = weights(4);
    sums[2].run = true;
    sums[2].writes.push((11, PAGE, 2 * PAGE));
    sums[3].reads.push((0, PAGE, 2 * PAGE, K_HOST));
    check("retry adds deferred writes", &sums, &[0, 4], &[2, 3]);
    sums[3].reads.clear();
    check("retry later accepts", &sums, &[0, 3, 4], &[2, 3]);
}

#[test]
fn respects_writes_in_the_middle_of_the_suffix() {
    let mut sums = weights(8);
    sums[0].reads.push((0, PAGE, 2 * PAGE, K_FILL));
    sums[5].title_writes.push((PAGE, 2 * PAGE));
    sums[5].reads.push((0, 4 * PAGE, 5 * PAGE, K_HOST));
    check("write in middle of suffix then removed", &sums, &[0, 6, 8], &[4, 5, 6]);
    let (_, observed) = run(baseline::plan_bounds, &sums);
    assert_eq!(observed[0].read, [(PAGE, 2 * PAGE)]);
    assert_eq!(observed[2].read, [(PAGE, 2 * PAGE)]);
}

#[test]
fn collects_both_old_reads_and_the_retry_slice_when_writes_remain() {
    for reader in [0, 4] {
        let mut sums = weights(8);
        sums[4].run = true;
        sums[reader].reads.push((0, PAGE, 2 * PAGE, K_FILL));
        sums[7].title_writes.push((PAGE, 2 * PAGE));
        check(&format!("retry reader {reader}"), &sums, &[0, 8], &[4, 5, 6, 7]);
        sums[7].title_writes[0] = (2 * PAGE, 3 * PAGE);
        check(&format!("retry disjoint reader {reader}"), &sums, &[0, 5, 8], &[4, 5]);
    }
}

#[test]
fn write_owner_and_refresh_envelopes_keep_their_meaning() {
    let mut sums = weights(4);
    sums[0].writes.push((11, 3 * PAGE, 4 * PAGE));
    sums[1].writes.push((12, 8 * PAGE, 9 * PAGE));
    sums[3].reads.push((11, 3 * PAGE, 4 * PAGE, K_REFRESH));
    check("single refresh of same shadow", &sums, &[0, 2, 4], &[2]);
    sums[3].reads[0].0 = 12;
    check("cross-shadow refresh", &sums, &[0, 4], &[2, 3]);
    sums[3].reads = vec![(11, 2 * PAGE, 3 * PAGE, K_REFRESH), (11, 5 * PAGE, 6 * PAGE, K_REFRESH)];
    check("same-shadow widened refresh", &sums, &[0, 4], &[2, 3]);
}

#[test]
fn retains_cross_owner_hazard_without_suffix_title_writes() {
    let mut sums = weights(4);
    sums[0].writes.push((11, 3 * PAGE, 4 * PAGE));
    sums[3].reads.push((12, 3 * PAGE, 4 * PAGE, K_REFRESH));
    check("owner hazard without title writes", &sums, &[0, 4], &[2, 3]);
}

#[test]
fn overlapping_writes_of_two_owners_block_same_owner_refresh() {
    let mut sums = weights(4);
    sums[0].writes = vec![(11, 2 * PAGE, 4 * PAGE), (12, 3 * PAGE, 4 * PAGE)];
    sums[3].reads.push((11, 3 * PAGE, 4 * PAGE, K_REFRESH));
    check("two owners overlap same-owner refresh", &sums, &[0, 4], &[2, 3]);
}

#[test]
fn endpoints_owner_dedup_noncarded_and_max_tries() {
    let mut sums = weights(16);
    sums[0].writes = vec![(11, PAGE, 2 * PAGE), (11, 2 * PAGE, 2 * PAGE), (21, PAGE, 3 * PAGE)];
    sums[1].writes = vec![(11, 2 * PAGE, 4 * PAGE), (0, 4 * PAGE, 5 * PAGE), (5, 8 * PAGE, 6 * PAGE)];
    sums[0].reads = vec![(0, 0, PAGE, K_HOST), (0, 3 * PAGE, 6 * PAGE, K_FILL)];
    sums[2].reads = vec![(0, PAGE, 4 * PAGE, K_COPY), (0, PAGE, PAGE, K_FILL)];
    sums[0].non_carded_refreshes = vec![14, 5, 14];
    sums[2].non_carded_refreshes = vec![8, 5];
    sums[15].non_carded_refreshes = vec![5];
    sums[15].title_writes = vec![(12 * PAGE, 13 * PAGE)];
    check("four refusals with mixed owner ranges", &sums, &[0, 16], &[8, 9, 10, 11]);
    let (_, attempts) = run(baseline::plan_bounds, &sums);
    assert_eq!(attempts[0].written, [(PAGE, 5 * PAGE)]);
    assert_eq!(attempts[0].by_copy, [(0, 4 * PAGE, 5 * PAGE), (11, PAGE, 4 * PAGE), (21, PAGE, 3 * PAGE)]);
    assert_eq!(attempts[0].read, [(0, 6 * PAGE)]);
    assert_eq!(attempts[0].non_carded, [14, 5, 8]);
}

#[test]
fn generated_attempt_prefixes_and_boundaries_match() {
    let mut state = 43_u64;
    let mut sample = |limit: usize| {
        state = state.wrapping_mul(6364136223846793005).wrapping_add(1);
        ((state >> 32) as usize) % limit
    };
    let mut split = 0;
    let mut attempts = 0;
    let mut counts = [(0, 0); 4];
    for case in 0..4096 {
        let count = sample(52);
        let mut sums = Vec::with_capacity(count);
        for _ in 0..count {
            let mut s = Summary {
                weight: sample(100) as u64,
                run: sample(16 + 8 * (case % 8)) == 0,
                ..Summary::default()
            };
            for _ in 0..sample(8) {
                let from = sample(128) * PAGE;
                let kind = sample(4) as u8;
                let owner = if kind == K_REFRESH { 1 + sample(16) } else { 0 };
                s.reads.push((owner, from, from + PAGE * sample(4), kind));
                if kind == K_REFRESH && sample(4) == 0 {
                    s.non_carded_refreshes.push(owner);
                }
            }
            for _ in 0..sample(4) {
                let from = sample(128) * PAGE;
                s.writes.push((sample(16), from, from + PAGE * sample(4)));
            }
            for _ in 0..sample(5) {
                let from = sample(128) * PAGE;
                let to = match sample(5) {
                    0 => from,
                    1 => from.saturating_sub(PAGE),
                    _ => from + PAGE * (1 + sample(3)),
                };
                s.title_writes.push((from, to));
            }
            sums.push(s);
        }
        let old = run(baseline::plan_bounds, &sums);
        for (i, (arm, plan, skips_run)) in ARMS.into_iter().enumerate() {
            let (skipped, queries) = compare(&format!("generated {case} {arm}"), &sums, skips_run, &old, &run(plan, &sums));
            counts[i].0 += skipped;
            counts[i].1 += queries;
        }
        split += usize::from(old.0.len() > 2);
        attempts += old.1.len();
    }
    assert!(split > 0 && split < 4096);
    for ((arm, _, _), (skipped, queries)) in ARMS.into_iter().zip(counts) {
        println!("COVERAGE\t{arm}\t4096\t{split}\t{attempts}\t{skipped}\t{queries}");
    }
}

#[cfg(test)]
mod oracle;

#[test]
fn keeps_a_read_straddling_both_envelope_edges() {
    let mut sums = weights(2);
    sums.iter_mut().for_each(|s| s.weight = 64);
    sums[0].reads = vec![(0, 2 * PAGE, 8 * PAGE, K_FILL)];
    sums[1].title_writes.push((4 * PAGE, 6 * PAGE));
    check("read straddles envelope", &sums, &[0, 2], &[1]);
}

#[test]
fn min_and_max_cover_interleaved_suffix_writes_in_both_orders() {
    let mut sums = weights(8);
    sums[0].reads.push((0, 4 * PAGE, 5 * PAGE, K_HOST));
    sums[7].title_writes = vec![(20 * PAGE, 22 * PAGE), (4 * PAGE, 6 * PAGE), (19 * PAGE, 21 * PAGE)];
    check("interleaved suffix writes include lower interval", &sums, &[0, 8], &[4, 5, 6, 7]);
    sums[0].reads[0] = (0, 21 * PAGE, 22 * PAGE, K_HOST);
    sums[7].title_writes.reverse();
    check("interleaved suffix writes include upper interval", &sums, &[0, 8], &[4, 5, 6, 7]);
    sums[0].reads[0] = (0, 8 * PAGE, 9 * PAGE, K_HOST);
    check("middle of envelope stays a write gap", &sums, &[0, 4, 8], &[4]);
}

#[test]
fn keeps_old_relevant_reads_when_the_envelope_shrinks_on_retry() {
    let mut sums = weights(8);
    sums[0].reads.push((0, 4 * PAGE, 5 * PAGE, K_HOST));
    sums[4].title_writes.push((25 * PAGE, 26 * PAGE));
    sums[4].run = true;
    sums[7].title_writes.push((4 * PAGE, 6 * PAGE));
    check("shrunken suffix still needs old read", &sums, &[0, 8], &[4, 5, 6, 7]);
}

#[test]
fn excludes_boundary_contacts_and_empty_reads() {
    let mut sums = weights(2);
    sums.iter_mut().for_each(|s| s.weight = 64);
    sums[0].reads = vec![(0, PAGE, 2 * PAGE, K_FILL), (0, 3 * PAGE, 4 * PAGE, K_HOST), (0, 2 * PAGE, 2 * PAGE, K_REFRESH)];
    sums[1].title_writes.push((2 * PAGE, 3 * PAGE));
    check("touches envelope without overlap", &sums, &[0, 1, 2], &[1]);
    let (_, observed) = run(envelope::plan_bounds, &sums);
    assert!(observed[0].read.is_empty(), "touching and empty reads should take no space");
}

#[test]
fn large_endpoints_and_empty_suffix_ranges_use_no_address_arithmetic() {
    let mut sums = weights(2);
    sums.iter_mut().for_each(|s| s.weight = 64);
    let end = usize::MAX;
    sums[0].reads = vec![(0, end - 3, end, K_HOST), (0, 0, 1, K_FILL), (9, end, end, K_REFRESH)];
    sums[1].title_writes = vec![(end - 1, end), (end, end), (end, 0)];
    check("read and write reach max address", &sums, &[0, 2], &[1]);
    sums[0].reads[0].2 = end - 1;
    check("near-max contact stays disjoint", &sums, &[0, 1, 2], &[1]);
    sums[1].title_writes.remove(0);
    sums[1].title_writes.push((0, 0));
    check("suffix has only empty and reversed writes", &sums, &[0, 1, 2], &[1]);
    let (_, observed) = run(envelope::plan_bounds, &sums);
    assert!(observed[0].read.is_empty());
}

#[test]
fn reversed_disjoint_reads_leave_a_gap() {
    let mut sums = weights(2);
    sums.iter_mut().for_each(|s| s.weight = 64);
    sums[0].reads = vec![(0, 4 * PAGE, 6 * PAGE, K_FILL), (0, PAGE, 2 * PAGE, K_FILL)];
    sums[1].title_writes.push((2 * PAGE, 3 * PAGE));
    check("reverse disjoint reads", &sums, &[0, 1, 2], &[1]);
}

#[test]
fn leading_touch_and_containment_preserve_the_new_start() {
    let mut sums = weights(2);
    sums.iter_mut().for_each(|s| s.weight = 64);
    sums[0].reads = vec![(0, 4 * PAGE, 6 * PAGE, K_FILL), (0, 5 * PAGE, 6 * PAGE, K_REFRESH), (0, 2 * PAGE, 4 * PAGE, K_HOST)];
    sums[1].title_writes.push((2 * PAGE, 3 * PAGE));
    check("front contact and contained read", &sums, &[0, 2], &[1]);
}

#[test]
fn drops_empty_and_reversed_reads_before_any_merge() {
    let mut sums = weights(2);
    sums.iter_mut().for_each(|s| s.weight = 64);
    sums[0].reads = vec![(0, PAGE, 3 * PAGE, K_FILL), (0, 5 * PAGE, 5 * PAGE, K_HOST), (0, 8 * PAGE, 6 * PAGE, K_REFRESH)];
    sums[1].title_writes.push((11 * PAGE, 12 * PAGE));
    check("invalid read ranges", &sums, &[0, 1, 2], &[1]);
}
