import argparse
from difflib import unified_diff
from pathlib import Path
import subprocess


BASE = "67b7e005e44c8b204a94263b6de42084613d6dc9"
HOST = "crates/larp-gpu/src/host.rs"
SENDPREP = "crates/larp-gpu/src/host/sendprep.rs"


def section(text, start, stop):
    at = text.index(start)
    return text[at : text.index(stop, at)]


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected one match for {old!r}")
    return text.replace(old, new)


def git_show(repo, file):
    return subprocess.check_output(["git", "-C", str(repo), "show", f"{BASE}:{file}"], text=True)


TAKE = """    fn take(&mut self, s: &Summary) {
        super::join_ranges(&mut self.written, s.writes.iter().map(|&(_, a, b)| (a, b)));
        super::join_copy_ranges(&mut self.by_copy, s.writes.iter().copied());
        super::join_ranges(&mut self.read, s.reads.iter().map(|&(_, a, b, _)| (a, b)));
        for &copy in &s.non_carded_refreshes {
"""
BATCH = """    fn take(&mut self, sums: &[Summary]) {
        let writes = || sums.iter().flat_map(|s| s.writes.iter().copied());
        super::join_ranges(&mut self.written, writes().map(|(_, a, b)| (a, b)));
        super::join_copy_ranges(&mut self.by_copy, writes());
        let reads = sums.iter().flat_map(|s| s.reads.iter().map(|&(_, a, b, _)| (a, b)));
        super::join_ranges(&mut self.read, reads);
        for &copy in sums.iter().flat_map(|s| &s.non_carded_refreshes) {
"""
LOOP = "    for j in 1..n {\n"
ACCEPT = "        if is_cut_safe(&prefix, &sums[j..]) {\n"
UPDATE = """        // The prefix is only queried at attempted cuts.
        prefix.take(&sums[prefix_end..j]);
        prefix_end = j;
"""


def batched(text):
    text = replace_once(text, TAKE, BATCH)
    text = replace_once(text, "    let mut prefix = Prefix::default();\n    let mut tries", "    let mut prefix = Prefix::default();\n    let mut prefix_end = 0;\n    let mut tries")
    text = replace_once(text, "        prefix.take(&sums[j - 1]);\n", "")
    return replace_once(text, ACCEPT, UPDATE + ACCEPT)


def early_exit(text):
    text = replace_once(text, LOOP, LOOP + "        if t >= targets.len() {\n            break;\n        }\n")
    return replace_once(text, "if t >= targets.len() || weight < targets[t] {", "if weight < targets[t] {")


def slice_test_inputs(tests):
    tests = replace_once(tests, "p1.take(&sums[0]);", "p1.take(&sums[..1]);")
    return replace_once(tests, "p1.take(&sums[1]);", "p1.take(&sums[1..2]);")


def helper_metrics(helpers):
    old = "    ranges.sort_unstable();\n"
    common = """    #[cfg(join_metrics)]
    {
        crate::metrics::joined(ranges.len());
        ranges.sort_unstable_by(|left, right| {
            crate::metrics::comparison();
            left.cmp(right)
        });
    }
    #[cfg(not(join_metrics))]
    ranges.sort_unstable();
"""
    assert helpers.count(old) == 2
    return helpers.replace(old, common)


def module(label, planner, constants, upstream_tests):
    planner = replace_once(planner, "fn plan_bounds(", "pub(super) fn plan_bounds(")
    planner = replace_once(
        planner,
        ACCEPT,
        "        #[cfg(test)]\n"
        "        super::record_attempt(j, &prefix.written, &prefix.by_copy, &prefix.read, "
        "&prefix.non_carded_refreshes);\n" + ACCEPT,
    )
    if "fn take(&mut self, s: &Summary) {" in planner:
        planner = replace_once(
            planner,
            "fn take(&mut self, s: &Summary) {",
            "fn take(&mut self, s: &Summary) {\n        #[cfg(join_metrics)]\n        super::metrics::take(1);",
        )
    else:
        planner = replace_once(
            planner,
            "fn take(&mut self, sums: &[Summary]) {",
            "fn take(&mut self, sums: &[Summary]) {\n        #[cfg(join_metrics)]\n        super::metrics::take(sums.len());",
        )
    for field, call, index in (('written', 'join_ranges', 0), ('by_copy', 'join_copy_ranges', 1), ('read', 'join_ranges', 2)):
        site = f"        super::{call}(&mut self.{field},"
        planner = replace_once(planner, site, f"        #[cfg(join_metrics)]\n        super::metrics::stage({index});\n" + site)
    return (
        f"\nmod {label} {{\n"
        "use super::{K_REFRESH, Summary};\n"
        "#[cfg(test)]\nuse super::{K_COPY, page_align};\n"
        + constants
        + planner
        + upstream_tests
        + "}\n"
    )


def patch(out, name, baseline, candidate):
    (out / name).write_text("".join(line if line != " \n" else "\n" for line in unified_diff(
        baseline.splitlines(keepends=True), candidate.splitlines(keepends=True),
        n=2, fromfile=f"a/{SENDPREP}", tofile=f"b/{SENDPREP}",
    )))


def main():
    cli = argparse.ArgumentParser(description="Extract submission planning from the pinned local Git object")
    cli.add_argument("repo", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--mutation", choices=["drop-old-prefix", "omit-retry-delta", "drop-write-owners"])
    args = cli.parse_args()
    host = git_show(args.repo, HOST)
    sendprep = git_show(args.repo, SENDPREP)
    helpers = section(host, "fn touches(ranges:", "/// Whether anything is in the air.")
    constants = section(sendprep, "const PARTS:", "const K_REFRESH:")
    summary = section(sendprep, "const K_REFRESH:", "#[derive(Default)]\nstruct Prefix").replace("super::", "crate::")
    planner = section(sendprep, "#[derive(Default)]\nstruct Prefix", "/// Cheap zero-allocation")
    upstream_tests = sendprep[sendprep.index("#[cfg(test)]\nmod tests {") :]
    early = early_exit(planner)
    candidate = batched(planner)
    both = batched(early)
    assert both == early_exit(candidate)

    if args.mutation == "drop-old-prefix":
        candidate = replace_once(candidate, "&sums[prefix_end..j]", "&sums[j - 1..j]")
    if args.mutation == "omit-retry-delta":
        candidate = replace_once(candidate, "        prefix.take(&sums[prefix_end..j]);\n", "        if prefix_end == 0 { prefix.take(&sums[..j]); }\n")
    if args.mutation == "drop-write-owners":
        candidate = replace_once(candidate, "super::join_copy_ranges(&mut self.by_copy, writes());", "super::join_copy_ranges(&mut self.by_copy, writes().map(|(_, a, b)| (0, a, b)));")

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "generated.rs").write_text(
        helper_metrics(helpers)
        + summary
        + module("upstream", planner, constants, upstream_tests)
        + module("early", early, constants, upstream_tests)
        + module("batch", candidate, constants, slice_test_inputs(upstream_tests))
        + module("both", both, constants, slice_test_inputs(upstream_tests))
    )
    if args.mutation is None:
        candidate_source = replace_once(sendprep, planner, candidate)
        proposed_source = replace_once(sendprep, planner, both)
        patch(args.out, "batch-only.patch", sendprep, replace_once(candidate_source, upstream_tests, slice_test_inputs(upstream_tests)))
        patch(args.out, "batch-over-early-exit.patch", replace_once(sendprep, planner, early), replace_once(proposed_source, upstream_tests, slice_test_inputs(upstream_tests)))


if __name__ == "__main__":
    main()
