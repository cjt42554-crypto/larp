use std::sync::Arc;

mod watch {
    pub(super) const PAGE: usize = 64 * 1024;
}

struct Shadow(bool);

impl Shadow {
    fn carded(&self) -> bool {
        self.0
    }
}

enum Step {
    Copy(usize, usize, usize, ()),
    Fill(usize, usize, usize, ()),
    HostRead(usize, usize, ()),
    Refresh(Arc<Shadow>, usize, usize, ()),
    Exact(Arc<Shadow>, usize, usize, ()),
    GpuWrite(Arc<Shadow>, usize, usize),
    Run(()),
    Host(()),
}

struct Deferred {
    copies: Vec<Step>,
    backs: Vec<(usize, usize, [usize; 3])>,
}

struct HostList(Deferred);

impl HostList {
    fn deferred(&self) -> &Deferred {
        &self.0
    }
}

include!("generated.rs");

type Planner = fn(&[Summary]) -> Vec<usize>;
const PLANNERS: [(&str, Planner); 3] = [
    ("batched", baseline::plan_bounds),
    ("conditional_reads", conditional::plan_bounds),
    ("conditional_empty_guard", guarded::plan_bounds),
];
const PAGE: usize = watch::PAGE;

// Layout matches the parent host-list diagnostic for the fill and copy shapes.
// Numeric range identities are sufficient to build real sendprep summaries.
struct Input {
    lists: Vec<HostList>,
    written: Vec<(usize, usize)>,
    by_copy: Vec<(usize, usize, usize)>,
}

impl Input {
    fn new(count: usize, mode: &str) -> Self {
        let mut written = Vec::new();
        let mut by_copy = Vec::new();
        let lists = (0..count)
            .map(|i| {
                let base = (i * 256 + 16) * PAGE;
                let fills = match mode {
                    "fill_tiny" => 1,
                    mode if mode.starts_with("fill") => 24,
                    _ => 16,
                };
                let mut copies = Vec::new();
                for k in 0..fills {
                    let from = if mode == "fill_shared_page" { 16 * PAGE + k * 256 } else { base + k * 2 * PAGE };
                    let len = if mode == "fill_tiny" { 48 * PAGE } else { 256 };
                    copies.push(Step::Fill(base + 192 * PAGE + k * 256, from, len, ()));
                }
                if !mode.starts_with("fill") {
                    for k in 0..4 {
                        let src = base + (80 + 2 * k) * PAGE;
                        let dst = base + (128 + 2 * k) * PAGE;
                        copies.push(Step::Copy(dst, src, 256, ()));
                        if mode != "copy_no_prior_writes" {
                            written.push((src, src + 256));
                            by_copy.push((0, src, src + 256));
                        }
                    }
                }
                HostList(Deferred { copies, backs: Vec::new() })
            })
            .collect();
        Self { lists, written, by_copy }
    }

    fn prepare(&self) -> Vec<Summary> {
        let (written, by_copy) = (self.written.clone(), self.by_copy.clone());
        self.lists
            .iter()
            .map(|list| summary(&[list], Some((&written, &by_copy))))
            .collect()
    }
}

#[cfg(test)]
#[derive(Debug, PartialEq, Eq)]
struct Attempt {
    cut: usize,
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
fn record_attempt(cut: usize, written: &[(usize, usize)], by_copy: &[(usize, usize, usize)], read: &[(usize, usize)], non_carded: &[usize]) {
    ATTEMPTS.with_borrow_mut(|log| log.push(Attempt {
        cut,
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
    assert_eq!(old.0, bounds, "{case} upstream bounds");
    assert_eq!(old.1.iter().map(|a| a.cut).collect::<Vec<_>>(), attempts, "{case} upstream attempts");
    compare(case, sums, &old, &run(conditional::plan_bounds, sums));
    compare(case, sums, &old, &run(guarded::plan_bounds, sums));
    println!("{case}\t{bounds:?}\t{attempts:?}");
}

#[cfg(test)]
fn compare(case: &str, sums: &[Summary], old: &(Vec<usize>, Vec<Attempt>), new: &(Vec<usize>, Vec<Attempt>)) -> usize {
    assert_eq!(old.0, new.0, "{case} boundaries");
    assert_eq!(old.1.len(), new.1.len(), "{case} attempt count");
    let mut expected_read: &[(usize, usize)] = &[];
    let mut required = 0;
    for (reference, candidate) in old.1.iter().zip(&new.1) {
        let j = reference.cut;
        assert_eq!(j, candidate.cut, "{case} attempted cut");
        assert_eq!(reference.written, candidate.written, "{case} written at {j}");
        assert_eq!(reference.by_copy, candidate.by_copy, "{case} by_copy at {j}");
        assert_eq!(reference.non_carded, candidate.non_carded, "{case} non_carded at {j}");
        if sums[j..].iter().any(|s| !s.title_writes.is_empty()) {
            expected_read = &reference.read;
            required += 1;
        }
        assert_eq!(expected_read, candidate.read, "{case} reads at {j}");
    }
    required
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
    let (_, observed) = run(conditional::plan_bounds, &sums);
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
fn omits_reads_in_tiny_and_dense_fill_only_cuts() {
    let tiny = Input::new(2, "fill_tiny").prepare();
    assert!(tiny.iter().all(|s| s.weight == 50 && s.reads.len() == 1));
    check("tiny fill", &tiny, &[0, 1, 2], &[1]);
    let dense = Input::new(48, "fill_shared_page").prepare();
    check("dense one shared page", &dense, &[0, 24, 48], &[24]);
    let (_, observed) = run(conditional::plan_bounds, &dense);
    assert!(observed[0].read.is_empty());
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
fn endpoints_owner_dedup_noncarded_and_max_tries() {
    let mut sums = weights(16);
    sums[0].writes = vec![(11, PAGE, 2 * PAGE), (11, 2 * PAGE, 2 * PAGE), (21, PAGE, 3 * PAGE)];
    sums[1].writes = vec![(11, 2 * PAGE, 4 * PAGE), (0, 4 * PAGE, 5 * PAGE), (5, 8 * PAGE, 6 * PAGE)];
    sums[0].reads = vec![(0, 0, PAGE, K_HOST), (0, 3 * PAGE, 6 * PAGE, K_FILL)];
    sums[2].reads = vec![(0, PAGE, 4 * PAGE, K_COPY), (0, PAGE, PAGE, K_FILL)];
    sums[0].non_carded_refreshes = vec![14, 5, 14];
    sums[2].non_carded_refreshes = vec![8, 5];
    sums[15].non_carded_refreshes = vec![5];
    check("four refusals with mixed owner ranges", &sums, &[0, 16], &[8, 9, 10, 11]);
    let (_, attempts) = run(baseline::plan_bounds, &sums);
    assert_eq!(attempts[0].written, [(PAGE, 5 * PAGE)]);
    assert_eq!(attempts[0].by_copy, [(0, 4 * PAGE, 5 * PAGE), (11, PAGE, 4 * PAGE), (21, PAGE, 3 * PAGE)]);
    assert_eq!(attempts[0].read, [(0, 6 * PAGE)]);
    assert_eq!(attempts[0].non_carded, [14, 5, 8]);
}

#[test]
fn actual_summary_shapes_and_mixed_production_steps() {
    for (count, mode) in [(12, "fill"), (48, "fill"), (12, "copy"), (48, "copy")] {
        let sums = Input::new(count, mode).prepare();
        assert!(sums.iter().all(|s| s.reads.len() == 24));
        assert!(sums.iter().all(|s| s.writes.len() == usize::from(mode == "copy") * 4));
        check(&format!("{mode}{count}"), &sums, &[0, count / 2, count], &[count / 2]);
    }

    let a = Arc::new(Shadow(true));
    let b = Arc::new(Shadow(false));
    let groups = [
        HostList(Deferred { copies: vec![Step::GpuWrite(a.clone(), 3 * PAGE, PAGE), Step::Refresh(b.clone(), 8 * PAGE, 256, ()), Step::Host(())], backs: vec![(0, 12 * PAGE, [16, 2, 256])] }),
        HostList(Deferred { copies: vec![Step::Exact(a.clone(), 6 * PAGE, 256, ()), Step::HostRead(PAGE, 256, ()), Step::Run(())], backs: Vec::new() }),
        HostList(Deferred { copies: vec![Step::Refresh(a, 4 * PAGE, 256, ()), Step::Exact(b, 9 * PAGE, 256, ())], backs: Vec::new() }),
    ];
    let mut sums: Vec<_> = groups.iter().map(|h| summary(&[h], Some((&[], &[])))).collect();
    // Raise synthetic weights to the planner threshold independently of the hazard fixture.
    for s in &mut sums {
        s.weight = 64;
    }
    check("recorded refresh exact readback and run", &sums, &[0, 3], &[2]);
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
    let mut required = 0;
    for case in 0..2048 {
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
            for _ in 0..sample(2) {
                let from = sample(128) * PAGE;
                s.title_writes.push((from, from + PAGE));
            }
            sums.push(s);
        }
        let old = run(baseline::plan_bounds, &sums);
        let new = run(conditional::plan_bounds, &sums);
        required += compare(&format!("generated {case}"), &sums, &old, &new);
        compare(&format!("guarded generated {case}"), &sums, &old, &run(guarded::plan_bounds, &sums));
        split += usize::from(old.0.len() > 2);
        attempts += old.1.len();
    }
    assert!(split > 0 && split < 2048);
    assert!(required > 0 && required < attempts);
    println!("2048 identical boundary vectors, {split} split, {attempts} attempts with equal writers and owners, {required} with equal required reads");
}

#[cfg(not(test))]
const DIAGNOSTICS: [(&str, usize, &str); 7] = [
    ("tiny", 2, "fill_tiny"),
    ("fill48", 48, "fill"),
    ("fill48_one_shared_page", 48, "fill_shared_page"),
    ("fill48_one_shared_page_with_title_write", 48, "fill_shared_page"),
    ("fill256_one_shared_page", 256, "fill_shared_page"),
    ("copy48", 48, "copy"),
    ("copy48_four_rejections", 48, "copy"),
];

#[cfg(not(test))]
fn diagnostic_sums(case: &str, input: &Input) -> Vec<Summary> {
    let mut sums = input.prepare();
    match case {
        "fill48_one_shared_page_with_title_write" => sums.last_mut().unwrap().title_writes.push((64 * PAGE, 65 * PAGE)),
        "copy48_four_rejections" => sums[27].run = true,
        _ => {}
    }
    sums
}

#[cfg(join_metrics)]
mod metrics {
    use std::cell::Cell;

    #[derive(Clone, Copy, Default)]
    pub(super) struct Counts {
        pub(super) calls: usize,
        pub(super) nonempty: usize,
        pub(super) rows: usize,
        pub(super) max_rows: usize,
        pub(super) peak_live_elements: usize,
        pub(super) comparisons: usize,
    }

    thread_local! {
        static STAGE: Cell<usize> = const { Cell::new(0) };
        static TOTAL: Cell<(usize, usize)> = const { Cell::new((0, 0)) };
        static COUNTS: Cell<[Counts; 3]> = Cell::new([Counts::default(); 3]);
    }

    pub(super) fn stage(index: usize) {
        STAGE.set(index);
    }

    pub(super) fn take(lists: usize) {
        let (calls, total) = TOTAL.get();
        TOTAL.set((calls + 1, total + lists));
    }

    pub(super) fn joined(rows: usize) {
        let mut counts = COUNTS.get();
        let current = &mut counts[STAGE.get()];
        current.calls += 1;
        current.nonempty += usize::from(rows != 0);
        current.rows += rows;
        current.max_rows = current.max_rows.max(rows);
        COUNTS.set(counts);
    }

    pub(super) fn comparison() {
        let mut counts = COUNTS.get();
        counts[STAGE.get()].comparisons += 1;
        COUNTS.set(counts);
    }

    pub(super) fn live_caps(input: usize, output: usize) {
        let mut counts = COUNTS.get();
        let current = &mut counts[STAGE.get()];
        current.peak_live_elements = current.peak_live_elements.max(input + output);
        COUNTS.set(counts);
    }

    pub(super) fn finish() -> ((usize, usize), [Counts; 3]) {
        (TOTAL.replace((0, 0)), COUNTS.replace([Counts::default(); 3]))
    }
}

#[cfg(all(not(test), join_metrics))]
fn main() {
    println!("case\tplanner\tvector\tprefix_calls\tlists_taken\tjoin_calls\tnonempty_output_vecs\trows_sorted_and_scanned\tmax_rows\tpeak_live_capacity_bytes\tsort_comparisons");
    for (case, count, mode) in DIAGNOSTICS {
        let input = Input::new(count, mode);
        let sums = diagnostic_sums(case, &input);
        let expected = baseline::plan_bounds(&sums);
        metrics::finish();
        for (method, plan) in PLANNERS {
            assert_eq!(plan(&sums), expected);
            let ((calls, lists), stages) = metrics::finish();
            for (name, c) in ["written", "by_copy", "read"].into_iter().zip(stages) {
                let bytes_per_item = std::mem::size_of::<usize>() * if name == "by_copy" { 3 } else { 2 };
                println!("{case}\t{method}\t{name}\t{calls}\t{lists}\t{}\t{}\t{}\t{}\t{}\t{}", c.calls, c.nonempty, c.rows, c.max_rows, c.peak_live_elements * bytes_per_item, c.comparisons);
            }
        }
    }
}

#[cfg(all(not(test), not(join_metrics)))]
fn median_ns(iterations: usize, mut run: impl FnMut()) -> f64 {
    let mut samples = [0.0; 5];
    for time in &mut samples {
        let start = std::time::Instant::now();
        for _ in 0..iterations {
            run();
        }
        *time = start.elapsed().as_nanos() as f64 / iterations as f64;
    }
    samples.sort_by(f64::total_cmp);
    samples[2]
}

#[cfg(all(not(test), not(join_metrics)))]
fn main() {
    use std::hint::black_box;
    println!("case\tstage\tplanner\tdebug_assertions\tmedian_ns\titerations_per_sample\tsamples");
    let debug = cfg!(debug_assertions);
    for (case, count, mode) in DIAGNOSTICS {
        let input = Input::new(count, mode);
        let summaries = diagnostic_sums(case, &input);
        let expected = baseline::plan_bounds(&summaries);
        let loops = if case == "tiny" { 8000 } else { 36 };
        let prepare = median_ns(loops, || { black_box(black_box(&input).prepare()); });
        println!("{case}\tsummary\tshared\t{debug}\t{prepare:.1}\t{loops}\t5");
        for (name, plan) in PLANNERS {
            assert_eq!(plan(&summaries), expected, "{name} {case}");
        }
        let mut recorded = [[0.0; 9]; 3];
        for sample in 0..9 {
            for step in 0..3 {
                let planner = if sample % 2 == 0 { step } else { 2 - step };
                let plan = PLANNERS[planner].1;
                let start = std::time::Instant::now();
                for _ in 0..loops {
                    black_box(black_box(plan)(black_box(&summaries)));
                }
                recorded[planner][sample] = start.elapsed().as_nanos() as f64 / loops as f64;
            }
        }
        for (index, (name, _)) in PLANNERS.iter().enumerate() {
            recorded[index].sort_by(f64::total_cmp);
            println!("{case}\tplan\t{name}\t{debug}\t{:.1}\t{loops}\t9", recorded[index][4]);
        }
    }
}
