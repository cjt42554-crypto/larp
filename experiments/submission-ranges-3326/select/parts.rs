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

const SHAPES: [Shape; 17] = [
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
fn copies_at(shape: Shape, i: usize) -> usize {
    shape.copies
        + usize::from(
            (shape.name == "early-copy" && i == 0)
                || (shape.name == "late-copy" && i + 1 == shape.lists),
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
                    for k in 0..shape.fills {
                        let start = base
                            + if shape.clustered {
                                k * 256
                            } else {
                                k * 2 * page
                            };
                        steps.copies.push(Step::Fill(
                            base + 192 * page + k * 256,
                            start,
                            if shape.name == "tiny" { 48 * page } else { 256 },
                            StepFrom::FillTable,
                        ));
                    }
                    for k in 0..copies_at(shape, i) {
                        let src = base + (80 + 2 * k) * page;
                        let dst = if shape.aliases && k == 0 && i + 1 == shape.lists {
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
                shape.parts * (shape.fills + 2 * copies_at(shape, index))
            );
            assert_eq!(s.title_writes.len(), copies_at(shape, index));
            assert_eq!(s.writes.len(), copies_at(shape, index));
            assert_eq!(
                s.weight as usize,
                shape.parts * (1 + shape.fills + copies_at(shape, index))
                    + usize::from(s.run)
                    + 48 * usize::from(matches!(shape.name, "tiny" | "copy2"))
            );
        }
        let mut want = vec![0];
        if let Some(cut) = shape.cut {
            want.push(cut);
        }
        want.push(shape.lists);
        let methods: [(&str, Planner); 4] = [
            ("upstream", super::baseline_probe),
            ("conditional", plan_bounds),
            ("single", super::single_probe),
            ("inplace", super::inplace_probe),
        ];
        for (name, planner) in methods {
            assert_eq!(planner(&sums), want, "{name} {}", shape.name);
            timed(planner, &hosts, &line, 25);
        }
        let iterations = match shape.name {
            "tiny" | "copy2" => 8000,
            "dense256" => 18,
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
