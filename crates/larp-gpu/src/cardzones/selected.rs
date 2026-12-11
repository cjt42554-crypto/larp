// SPDX-License-Identifier: GPL-3.0-or-later
//! The four compute programs tracked in the local #4184 experiment.

use super::Sum;
use std::collections::HashMap;
use std::fmt::Write;

const PROGRAMS: [&str; 4] = [
    "f8425d3c03df62a0",
    "e4576c6eca0f8ce3",
    "0709e8356abd9082",
    "b22a16a178976e1b",
];

#[derive(Clone, Copy, Default)]
pub(super) struct Queue {
    hz: Option<u64>,
    programs: [Option<Sum>; PROGRAMS.len()],
}

impl Queue {
    pub(super) fn from_sums(hz: Option<u64>, sums: Option<&HashMap<String, Sum>>) -> Self {
        let mut out = Self { hz, ..Self::default() };
        for (name, sum) in sums.into_iter().flatten() {
            // `program` appends the canonical name in brackets when a display name is set.
            let name = name
                .rsplit_once(" [")
                .and_then(|(_, label)| label.strip_suffix(']'))
                .unwrap_or(name);
            let Some(hash) = name.strip_prefix("compute ") else { continue };
            let Some(index) = PROGRAMS.iter().position(|candidate| *candidate == hash) else { continue };
            let row = out.programs[index].get_or_insert_with(Sum::default);
            row.stretches += sum.stretches;
            row.ticks += sum.ticks;
            row.longest = row.longest.max(sum.longest);
        }
        out
    }
}

pub(super) fn report(frames: u64, full: u64, queues: &[Queue; 2]) -> String {
    let mut text = format!(r#"{{"schema":1,"frames":{frames},"marks_not_taken":{full},"queues":{{"#);
    for (index, (queue, values)) in ["graphics", "compute"].into_iter().zip(queues).enumerate() {
        if index > 0 {
            text.push(',');
        }
        write!(text, r#""{queue}":{{"clock_hz":"#).unwrap();
        match values.hz {
            Some(hz) => write!(text, "{hz}").unwrap(),
            None => text.push_str("null"),
        }
        text.push_str(r#", "zones":{"#);
        for (index, (hash, sum)) in PROGRAMS.into_iter().zip(values.programs).enumerate() {
            if index > 0 {
                text.push(',');
            }
            write!(text, r#""{hash}":"#).unwrap();
            if let Some(sum) = sum {
                write!(text, r#"{{"stretches":{},"ticks":{},"longest_ticks":{}}}"#, sum.stretches, sum.ticks, sum.longest).unwrap();
            } else {
                text.push_str("null");
            }
        }
        text.push_str("}}");
    }
    text.push_str("}}");
    text
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn selects_a_light_program_by_hash_and_preserves_absence() {
        let zone = Sum { stretches: 2, ticks: 5, longest: 4 };
        let mut sums: HashMap<_, _> = (0..50)
            .map(|i| (format!("unrelated {i}"), Sum { stretches: 10, ticks: 100, longest: 20 }))
            .collect();
        sums.insert(format!("compute {}", PROGRAMS[0]), zone);
        sums.insert(format!("a display name [compute {}]", PROGRAMS[0]), Sum { stretches: 1, ticks: 8, longest: 8 });
        sums.insert(format!("a pixel name [pixel {}]", PROGRAMS[1]), zone);
        sums.insert(format!("compute {} + other", PROGRAMS[2]), zone);
        let q = Queue::from_sums(Some(1_000), Some(&sums));
        let got = q.programs[0].unwrap();
        assert_eq!((got.stretches, got.ticks, got.longest), (3, 13, 8));
        assert!(q.programs[1..].iter().all(Option::is_none));
        assert!(Queue::from_sums(None, None).programs.iter().all(Option::is_none));
    }

    #[test]
    fn preserves_zero_ticks_and_unavailable_queue_clocks() {
        let sums = HashMap::from([(format!("compute {}", PROGRAMS[0]), Sum { stretches: 1, ticks: 0, longest: 0 })]);
        let q = Queue::from_sums(None, Some(&sums));
        let got = report(0, 2, &[q, Queue::from_sums(Some(100), None)]);
        assert!(got.contains(r#""frames":0,"marks_not_taken":2"#));
        assert!(got.contains(r#""clock_hz":null"#));
        assert!(got.contains(r#""clock_hz":100"#));
        assert!(got.contains(r#"{"stretches":1,"ticks":0,"longest_ticks":0}"#));
        assert!(got.contains(&format!(r#""{}":null"#, PROGRAMS[1])));
    }
}
