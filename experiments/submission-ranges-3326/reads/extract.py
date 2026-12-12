import argparse
from difflib import unified_diff
from pathlib import Path
import hashlib
import subprocess


SOURCE = "crates/larp-gpu/src/host/sendprep.rs"
HOST = "67b7e005e44c8b204a94263b6de42084613d6dc9:crates/larp-gpu/src/host.rs"
APPROVED_BASIS = "8d1c66e8cfd68ce7ab4f7f32016b0444b30f62177fa86c5206e195e4700e47cf"


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected one match for {old!r}")
    return text.replace(old, new)


def candidate(text):
    text = replace_once(text, "fn take(&mut self, sums: &[Summary])", "fn take(&mut self, sums: &[Summary], rest: &[Summary])")
    read_join = (
        "        let reads = sums.iter().flat_map(|s| s.reads.iter().map(|&(_, a, b, _)| (a, b)));\n"
        "        super::join_ranges(&mut self.read, reads);\n"
    )
    text = replace_once(
        text, read_join,
        "        // Later cuts only shrink `rest`, so an omitted read can never be needed.\n"
        "        if rest.iter().any(|s| !s.title_writes.is_empty()) {\n"
        + "".join("    " + line for line in read_join.splitlines(keepends=True))
        + "        }\n",
    )
    text = replace_once(
        text,
        "        prefix.take(&sums[prefix_end..j]);\n        prefix_end = j;\n        if is_cut_safe(&prefix, &sums[j..]) {\n",
        "        let rest = &sums[j..];\n        prefix.take(&sums[prefix_end..j], rest);\n        prefix_end = j;\n        if is_cut_safe(&prefix, rest) {\n",
    )
    text = replace_once(text, "p1.take(&sums[..1]);", "p1.take(&sums[..1], &sums[1..]);")
    return replace_once(text, "p1.take(&sums[1..2]);", "p1.take(&sums[1..2], &sums[2..]);")


def short_circuit(text):
    check = "    if rest.iter().flat_map(|s| s.title_writes.iter()).any(|&(a, b)| super::touches(&p.read, a, b)) {\n"
    return replace_once(text, check, (
        "    if !p.read.is_empty()\n"
        "        && rest.iter().flat_map(|s| s.title_writes.iter()).any(|&(a, b)| super::touches(&p.read, a, b))\n"
        "    {\n"
    ))


def section(text, start, stop):
    at = text.index(start)
    return text[at : text.index(stop, at)]


def instrument(helpers):
    old = "    ranges.sort_unstable();\n"
    new = """    #[cfg(join_metrics)]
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
    old_drop = "    *ranges = out;\n"
    assert helpers.count(old_drop) == 2
    return helpers.replace(old, new).replace(
        old_drop, "    #[cfg(join_metrics)]\n    crate::metrics::live_caps(ranges.capacity(), out.capacity());\n" + old_drop
    )


def planner_module(label, text):
    constants = section(text, "const PARTS:", "const K_REFRESH:")
    planner = section(text, "#[derive(Default)]\nstruct Prefix", "/// Cheap zero-allocation")
    tests = text[text.index("#[cfg(test)]\nmod tests {") :]
    planner = replace_once(planner, "fn plan_bounds(", "pub(super) fn plan_bounds(")
    accept = "        if is_cut_safe(&prefix, "
    planner = replace_once(
        planner, accept,
        "        #[cfg(test)]\n"
        "        super::record_attempt(j, &prefix.written, &prefix.by_copy, &prefix.read, "
        "&prefix.non_carded_refreshes);\n" + accept,
    )
    take = section(planner, "    fn take(&mut self, sums:", "        let writes")
    planner = replace_once(planner, take, take + "        #[cfg(join_metrics)]\n        super::metrics::take(sums.len());\n")
    for field, index in (("written", 0), ("by_copy", 1), ("read", 2)):
        fn = "join_copy_ranges" if field == "by_copy" else "join_ranges"
        site = next(line for line in planner.splitlines(keepends=True) if f"super::{fn}(&mut self.{field}," in line)
        indent = site[:len(site) - len(site.lstrip())]
        planner = replace_once(planner, site, indent + "#[cfg(join_metrics)]\n" + indent + f"super::metrics::stage({index});\n" + site)
    return (
        f"\nmod {label} {{\n"
        "use super::{K_REFRESH, Summary};\n"
        "#[cfg(test)]\nuse super::{K_COPY, page_align};\n"
        + constants + planner + tests + "}\n"
    )


def mutate(proposed, name):
    if name == "inspect-only-last-suffix-list":
        return replace_once(proposed, "rest.iter().any(|s| !s.title_writes.is_empty())", "rest.last().is_some_and(|s| !s.title_writes.is_empty())")
    if name == "omit-retry-read-delta":
        return replace_once(proposed, "if rest.iter().any(|s| !s.title_writes.is_empty()) {", "if sums.len() > 1 && rest.iter().any(|s| !s.title_writes.is_empty()) {")
    if name == "gate-owner-data-as-well":
        return replace_once(proposed, "        let writes = ||", "        if rest.iter().all(|s| s.title_writes.is_empty()) { return; }\n        let writes = ||")
    if name == "always-build-reads":
        return replace_once(proposed, "if rest.iter().any(|s| !s.title_writes.is_empty()) {", "if true {")
    return proposed


def main():
    cli = argparse.ArgumentParser(description="Generate conditional-read patch from the batched planner")
    cli.add_argument("source", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--repo", type=Path, help="emit an isolated harness with helpers from the fixed Git object")
    cli.add_argument("--mutation", choices=["inspect-only-last-suffix-list", "omit-retry-read-delta", "gate-owner-data-as-well", "always-build-reads"])
    args = cli.parse_args()
    if hashlib.sha256(args.source.read_bytes()).hexdigest() != APPROVED_BASIS:
        raise ValueError("The batch planner differs from the verified baseline file")
    baseline = args.source.read_text()
    proposed = candidate(baseline)
    guarded = short_circuit(proposed)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, after in (("conditional-reads.patch", proposed), ("conditional-reads-empty-guard.patch", guarded)):
        (args.out / name).write_text("".join(line if line != " \n" else "\n" for line in unified_diff(
            baseline.splitlines(keepends=True), after.splitlines(keepends=True),
            n=2, fromfile=f"a/{SOURCE}", tofile=f"b/{SOURCE}",
        )))
    if args.repo:
        host = subprocess.check_output(["git", "-C", str(args.repo), "show", HOST], text=True)
        ranges = section(host, "fn touches(ranges:", "/// Whether anything is in the air.")
        summary = section(baseline, "const K_REFRESH:", "#[derive(Default)]\nstruct Prefix").replace("super::", "crate::")
        (args.out / "generated.rs").write_text(
            instrument(ranges) + summary + planner_module("baseline", baseline)
            + planner_module("conditional", mutate(proposed, args.mutation))
            + planner_module("guarded", guarded)
        )


if __name__ == "__main__":
    main()
