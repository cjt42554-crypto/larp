//! Optional Linux accounting at phase boundaries only.
use std::collections::BTreeMap;
use std::path::PathBuf;

pub(crate) fn snapshot() -> BTreeMap<PathBuf, (usize, usize)> {
    let mut tasks = BTreeMap::new();
    for entry in std::fs::read_dir("/proc/self/task").unwrap() {
        let path = entry.unwrap().path();
        let name = std::fs::read_to_string(path.join("comm")).unwrap();
        // Linux truncates the command name before the worker number.
        if !name.trim_end().starts_with("larp XMA decod") {
            continue;
        }
        let status = std::fs::read_to_string(path.join("status")).unwrap();
        let value = |prefix: &str| -> usize {
            status.lines().find_map(|s| s.strip_prefix(prefix)).unwrap().trim().parse().unwrap()
        };
        tasks.insert(path, (value("voluntary_ctxt_switches:"), value("nonvoluntary_ctxt_switches:")));
    }
    assert_eq!(tasks.len(), 2);
    tasks
}

pub(crate) fn report(before: BTreeMap<PathBuf, (usize, usize)>) {
    let after = snapshot();
    let mut voluntary = Vec::new();
    let mut involuntary = 0;
    for (task, (v, i)) in after {
        let old = before[&task];
        voluntary.push(v.checked_sub(old.0).unwrap());
        involuntary += i.checked_sub(old.1).unwrap();
    }
    voluntary.sort_unstable();
    println!("SWITCHES smaller={} larger={} involuntary={}", voluntary[0], voluntary[1], involuntary);
}
