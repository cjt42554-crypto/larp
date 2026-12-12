// SPDX-License-Identifier: GPL-3.0-or-later
//! Included in a disposable copy of host/sendprep.rs.
use super::{Summary, plan_bounds, reaches_min_weight, summary};
use crate::host::pix_test_support::mock_host_list;
use crate::host::{HostList, Line, Step, StepFrom};
use std::hint::black_box;
use std::sync::Mutex;
use std::time::Instant;

type Planner = fn(&[Summary]) -> Vec<usize>;

#[derive(Clone, Copy)]
struct Shape {
    name: &'static str,
    lists: usize,
    parts: usize,
    fills: usize,
    copies: usize,
    clustered: bool,
    run: Option<usize>,
    aliases: bool,
    cut: Option<usize>,
}

const SEPARATE: Shape = Shape {
    name: "fill12",
    lists: 12,
    parts: 1,
    fills: 24,
    copies: 0,
    clustered: false,
    run: None,
    aliases: false,
    cut: Some(6),
};

const MIXED: Shape = Shape {
    name: "copy12",
    fills: 16,
    copies: 4,
    ..SEPARATE
};

const FANOUT_COPIES: usize = 64;

const SHAPES: [Shape; 49] = [
    Shape {
        name: "retry-fanout-accept",
        lists: 256,
        fills: 1,
        copies: FANOUT_COPIES,
        cut: Some(128),
        ..SEPARATE
    },
    Shape {
        name: "retry-fanout-blocked",
        lists: 256,
        fills: 1,
        copies: FANOUT_COPIES,
        run: Some(131),
        cut: None,
        ..SEPARATE
    },
    Shape {
        name: "copy48-wide",
        lists: 48,
        fills: 16,
        copies: 4,
        run: None,
        cut: Some(24),
        ..SEPARATE
    },
    Shape {
        name: "copy48-half",
        lists: 48,
        fills: 16,
        copies: 4,
        run: None,
        cut: Some(24),
        ..SEPARATE
    },
    Shape {
        name: "copy48-blocked",
        lists: 48,
        fills: 16,
        copies: 4,
        run: Some(27),
        cut: None,
        ..SEPARATE
    },
    Shape {
        name: "copy48-blocked-wide",
        lists: 48,
        fills: 16,
        copies: 4,
        run: Some(27),
        cut: None,
        ..SEPARATE
    },
    Shape {
        name: "gap-spread48",
        lists: 48,
        fills: 24,
        copies: 0,
        run: None,
        cut: Some(25),
        ..SEPARATE
    },
    Shape {
        name: "gap-spread256",
        lists: 256,
        fills: 24,
        copies: 0,
        run: None,
        cut: Some(129),
        ..SEPARATE
    },
    Shape {
        name: "gap-many-2",
        lists: 48,
        fills: 2,
        copies: 0,
        run: None,
        cut: Some(25),
        ..SEPARATE
    },
    Shape {
        name: "retry-left",
        lists: 48,
        fills: 24,
        copies: 0,
        run: Some(27),
        cut: Some(28),
        ..SEPARATE
    },
    Shape {
        name: "copy12-wide",
        lists: 12,
        fills: 16,
        copies: 4,
        run: None,
        cut: Some(6),
        ..SEPARATE
    },
    Shape {
        name: "copy12-half",
        lists: 12,
        fills: 16,
        copies: 4,
        run: None,
        cut: Some(6),
        ..SEPARATE
    },
    Shape {
        name: "copy12-retry",
        lists: 12,
        fills: 16,
        copies: 4,
        run: Some(6),
        cut: Some(7),
        ..SEPARATE
    },
    Shape {
        name: "copy12-retry-wide",
        lists: 12,
        fills: 16,
        copies: 4,
        run: Some(6),
        cut: Some(7),
        ..SEPARATE
    },
    Shape {
        name: "gap256",
        lists: 256,
        cut: Some(129),
        ..SEPARATE
    },
    Shape {
        name: "gap-ab256",
        lists: 256,
        cut: Some(129),
        ..SEPARATE
    },
    Shape {
        name: "conflict256",
        lists: 256,
        cut: None,
        ..SEPARATE
    },
    Shape {
        name: "left256",
        lists: 256,
        cut: Some(128),
        ..SEPARATE
    },
    Shape {
        name: "conflict-spread256",
        lists: 256,
        cut: None,
        ..SEPARATE
    },
    Shape {
        name: "left-ab256",
        lists: 256,
        cut: Some(128),
        ..SEPARATE
    },
    Shape {
        name: "same256",
        lists: 256,
        fills: 24,
        cut: Some(128),
        ..SEPARATE
    },
    Shape {
        name: "cluster256",
        lists: 256,
        fills: 24,
        cut: Some(128),
        ..SEPARATE
    },
    Shape {
        name: "touch256",
        lists: 256,
        fills: 24,
        cut: Some(128),
        ..SEPARATE
    },
    Shape {
        name: "ab256",
        lists: 256,
        fills: 24,
        cut: Some(128),
        ..SEPARATE
    },
    Shape {
        name: "eight256",
        lists: 256,
        fills: 24,
        cut: Some(128),
        ..SEPARATE
    },
    Shape {
        name: "mixed256",
        lists: 256,
        fills: 24,
        cut: Some(128),
        ..SEPARATE
    },
    Shape {
        name: "spread256",
        lists: 256,
        fills: 24,
        cut: Some(128),
        ..SEPARATE
    },
    Shape {
        name: "spread2-48",
        lists: 48,
        fills: 2,
        cut: Some(24),
        ..SEPARATE
    },
    Shape {
        name: "same48",
        lists: 48,
        fills: 24,
        cut: Some(24),
        ..SEPARATE
    },
    Shape {
        name: "cluster48",
        lists: 48,
        fills: 24,
        cut: Some(24),
        ..SEPARATE
    },
    Shape {
        name: "ab48",
        lists: 48,
        fills: 24,
        cut: Some(24),
        ..SEPARATE
    },
    Shape {
        name: "no-write256",
        lists: 256,
        fills: 24,
        cut: Some(128),
        ..SEPARATE
    },
    Shape {
        name: "copy2",
        lists: 2,
        fills: 0,
        copies: 1,
        cut: Some(1),
        ..SEPARATE
    },
    Shape {
        name: "early-copy",
        lists: 48,
        cut: Some(24),
        ..SEPARATE
    },
    Shape {
        name: "late-copy",
        lists: 48,
        cut: Some(24),
        ..SEPARATE
    },
    Shape {
        name: "tiny",
        lists: 2,
        fills: 1,
        cut: Some(1),
        ..SEPARATE
    },
    Shape {
        name: "sparse",
        lists: 48,
        fills: 2,
        cut: Some(24),
        ..SEPARATE
    },
    Shape {
        name: "single128",
        lists: 128,
        fills: 1,
        cut: Some(64),
        ..SEPARATE
    },
    Shape {
        name: "dense48",
        lists: 48,
        clustered: true,
        cut: Some(24),
        ..SEPARATE
    },
    Shape {
        name: "dense256",
        lists: 256,
        clustered: true,
        cut: Some(128),
        ..SEPARATE
    },
    SEPARATE,
    Shape {
        name: "fill48",
        lists: 48,
        cut: Some(24),
        ..SEPARATE
    },
    Shape {
        name: "dense12",
        clustered: true,
        ..SEPARATE
    },
    Shape {
        name: "multipart12",
        parts: 3,
        fills: 8,
        ..SEPARATE
    },
    MIXED,
    Shape {
        name: "copy48",
        lists: 48,
        cut: Some(24),
        ..MIXED
    },
    Shape {
        name: "run6",
        run: Some(6),
        cut: Some(7),
        ..SEPARATE
    },
    Shape {
        name: "run27",
        lists: 48,
        run: Some(27),
        cut: None,
        ..SEPARATE
    },
    Shape {
        name: "overlap",
        aliases: true,
        cut: None,
        ..MIXED
    },
];

// Only numeric range identities enter the planner. No deferred step runs.
fn is_retry_fanout(shape: Shape) -> bool {
    matches!(shape.name, "retry-fanout-accept" | "retry-fanout-blocked")
}

fn fills_at(shape: Shape, i: usize) -> usize {
    if is_retry_fanout(shape) && i >= shape.lists / 2 {
        return 0;
    }
    shape.fills
}

fn copies_at(shape: Shape, i: usize) -> usize {
    if is_retry_fanout(shape) {
        if i < shape.lists / 2 {
            return 0;
        }
        return shape.copies;
    }
    if i + 1 == shape.lists {
        match shape.name {
            "gap256" | "gap-ab256" | "gap-spread48" | "gap-spread256" | "gap-many-2" => return 2,
            "retry-left" => return 1,
            "conflict256" | "conflict-spread256" | "left256" | "left-ab256" => return 1,
            _ => {}
        }
    }
    shape.copies
        + usize::from(
            (shape.name == "early-copy" && i == 0)
                || (matches!(shape.name, "late-copy" | "same256" | "cluster256" | "touch256" | "ab256" | "eight256" | "mixed256" | "spread256" | "spread2-48" | "same48" | "cluster48" | "ab48") && i + 1 == shape.lists),
        )
}

fn inputs(shape: Shape) -> (Vec<Vec<HostList>>, Mutex<Line>) {
    let page = crate::watch::PAGE;
    let mut line = Line::new();
    let host_groups = (0..shape.lists)
        .map(|i| {
            (0..shape.parts)
                .map(|j| {
                    let list = mock_host_list().0;
                    let base = ((i * shape.parts + j) * 256 + 16) * page;
                    let mut steps = list.deferred();
                    for k in 0..fills_at(shape, i) {
                        let start = base
                            + if shape.clustered {
                                k * 256
                            } else {
                                k * 2 * page
                            };
                        let common = 16 * page;
                        let start = match shape.name {
                            "retry-fanout-accept" | "retry-fanout-blocked" => common,
                            "same256" | "same48" | "no-write256" | "conflict256" | "gap256" | "left256" => common,
                            "cluster256" | "cluster48" => base,
                            "ab256" | "ab48" | "gap-ab256" | "left-ab256" => common + 2 * (k % 2) * page,
                            "eight256" => common + 2 * (k % 8) * page,
                            "touch256" => common + (k % 2) * page,
                            "mixed256" if k + 1 != shape.fills => base,
                            _ => start,
                        };
                        steps.copies.push(Step::Fill(
                            base + 192 * page + k * 256,
                            start,
                            if is_retry_fanout(shape) {
                                (FANOUT_COPIES - 1) * page
                            } else if shape.name == "tiny" {
                                48 * page
                            } else {
                                256
                            },
                            StepFrom::FillTable,
                        ));
                    }
                    for k in 0..copies_at(shape, i) {
                        let src = base + (80 + 2 * k) * page;
                        let dst = if matches!(shape.name, "gap-spread48" | "gap-spread256" | "gap-many-2") {
                            if k == 0 { 8 * page } else { (shape.lists * 256 + 64) * page }
                        } else if i + 1 == shape.lists && k == 0 && matches!(
                            shape.name, "copy48-wide" | "copy48-blocked-wide" | "copy12-wide" |
                                        "copy12-retry-wide" | "retry-left" |
                                        "retry-fanout-accept" | "retry-fanout-blocked"
                        ) {
                            8 * page
                        } else if i + 1 == shape.lists && k == 0 && matches!(
                            shape.name, "copy48-half" | "copy12-half"
                        ) {
                            (shape.lists / 4 * 256 + 176) * page
                        } else if matches!(shape.name, "gap256" | "gap-ab256") {
                            (8 + 32 * k) * page
                        } else if matches!(shape.name, "left256" | "left-ab256") {
                            8 * page
                        } else if matches!(shape.name, "conflict256" | "conflict-spread256") {
                            16 * page + 128
                        } else if shape.aliases && k == 0 && i + 1 == shape.lists {
                            16 * page + 128
                        } else {
                            base + (128 + 2 * k) * page
                        };
                        steps.copies.push(Step::Copy(
                            dst,
                            src,
                            if shape.name == "copy2" {
                                48 * page
                            } else {
                                256
                            },
                            StepFrom::CopyRegion,
                        ));
                        line.written.push((src, src + 256));
                        line.by_copy.push((0, src, src + 256));
                    }
                    if j == 0 && shape.run == Some(i) {
                        steps
                            .copies
                            .push(Step::Run(Box::new(|| panic!("unexpected execution"))));
                    }
                    drop(steps);
                    list
                })
                .collect()
        })
        .collect();
    (host_groups, Mutex::new(line))
}

fn prepare(hosts: &[Vec<&HostList>], line: &Mutex<Line>) -> Vec<Summary> {
    assert!(reaches_min_weight(hosts));
    let (written, by_copy) = {
        let current = line.lock().unwrap();
        (current.written.clone(), current.by_copy.clone())
    };
    hosts
        .iter()
        .map(|h| summary(h, Some((&written, &by_copy))))
        .collect()
}

fn timed(plan: Planner, hosts: &[Vec<&HostList>], line: &Mutex<Line>, iters: usize) -> u128 {
    let start = Instant::now();
    for _ in 0..iters {
        let sums = prepare(black_box(hosts), black_box(line));
        black_box(black_box(plan)(&sums));
    }
    start.elapsed().as_nanos()
}

#[test]
#[ignore = "paired host-list preparation benchmark without GPU submission"]
fn paired_host_list_preparation() {
    const ORDERS: [[usize; 4]; 24] = [
        [0, 1, 2, 3],
        [0, 1, 3, 2],
        [0, 2, 1, 3],
        [0, 2, 3, 1],
        [0, 3, 1, 2],
        [0, 3, 2, 1],
        [1, 0, 2, 3],
        [1, 0, 3, 2],
        [1, 2, 0, 3],
        [1, 2, 3, 0],
        [1, 3, 0, 2],
        [1, 3, 2, 0],
        [2, 0, 1, 3],
        [2, 0, 3, 1],
        [2, 1, 0, 3],
        [2, 1, 3, 0],
        [2, 3, 0, 1],
        [2, 3, 1, 0],
        [3, 0, 1, 2],
        [3, 0, 2, 1],
        [3, 1, 0, 2],
        [3, 1, 2, 0],
        [3, 2, 0, 1],
        [3, 2, 1, 0],
    ];
    for shape in SHAPES {
        let (parts, line) = inputs(shape);
        let hosts: Vec<Vec<&HostList>> = parts.iter().map(|v| v.iter().collect()).collect();
        let sums = prepare(&hosts, &line);
        assert_eq!(sums.len(), shape.lists);
        for (index, s) in sums.iter().enumerate() {
            assert_eq!(s.run, shape.run == Some(index));
            assert_eq!(
                s.reads.len(),
                shape.parts * (fills_at(shape, index) + 2 * copies_at(shape, index))
            );
            assert_eq!(s.title_writes.len(), copies_at(shape, index));
            assert_eq!(s.writes.len(), copies_at(shape, index));
            assert_eq!(
                s.weight as usize,
                shape.parts * (1 + fills_at(shape, index) + copies_at(shape, index))
                    + usize::from(s.run)
                    + 48 * usize::from(matches!(shape.name, "tiny" | "copy2"))
                    + (FANOUT_COPIES - 1) * usize::from(is_retry_fanout(shape) && index < shape.lists / 2)
            );
        }
        // Check the intended pressure on read filtering from actual step summaries.
        if shape.name.contains("-wide") || shape.name.contains("-half")
            || shape.name.starts_with("gap-spread") || shape.name == "gap-many-2"
            || is_retry_fanout(shape)
        {
            let idx = shape.lists / 2;
            let writes = sums[idx..].iter().flat_map(|s| &s.title_writes);
            let lo = writes.clone().map(|x| x.0).min().unwrap();
            let hi = writes.map(|x| x.1).max().unwrap();
            let total = sums[..idx].iter().map(|s| s.reads.len()).sum::<usize>();
            let covered = sums[..idx].iter().flat_map(|s| &s.reads)
                .filter(|&&(_, a, b, _)| a < hi && lo < b).count();
            if shape.name.ends_with("-half") {
                assert!(covered > 0 && covered < total);
            } else {
                assert_eq!(covered, total);
            }
        }
        if is_retry_fanout(shape) {
            let first = shape.lists / 2;
            assert_eq!(sums[..first].iter().map(|s| s.weight).sum::<u64>(), (sums.iter().map(|s| s.weight).sum::<u64>() >> 1));
            for retry in 0..4 {
                assert_eq!(sums[first + retry..].iter().map(|s| s.title_writes.len()).sum::<usize>(), (first - retry) * FANOUT_COPIES);
            }
        }
        let mut want = vec![0];
        if let Some(cut) = shape.cut {
            want.push(cut);
        }
        want.push(shape.lists);
        let methods: [(&str, Planner); 4] = [
            ("inplace", plan_bounds),
            ("early", super::early_probe),
            ("envelope", super::envelope_probe),
            ("both", super::both_probe),
        ];
        for (name, planner) in methods {
            assert_eq!(planner(&sums), want, "{name} {}", shape.name);
            timed(planner, &hosts, &line, 25);
        }
        let iterations = match shape.name {
            "tiny" | "copy2" => 8000,
            _ if shape.lists == 256 => 18,
            "single128" => 70,
            _ if shape.lists > 12 => 120,
            _ => 360,
        };
        let bounds = want
            .iter()
            .map(usize::to_string)
            .collect::<Vec<_>>()
            .join(",");
        // All 24 permutations, with each taking its turn first or last.
        for (pair, order) in ORDERS.iter().enumerate() {
            for (pos, &which) in order.iter().enumerate() {
                let (name, planner) = methods[which];
                let elapsed = timed(planner, &hosts, &line, iterations);
                println!(
                    "\nPREP\t{}\t{}\t{}\t{}\t{}\t{}\t{}\t{}\t{}\t{}\t{}",
                    shape.name,
                    shape.lists,
                    shape.parts,
                    shape.fills,
                    shape.copies,
                    bounds,
                    pair,
                    pos,
                    name,
                    iterations,
                    elapsed
                );
            }
        }
    }
}
