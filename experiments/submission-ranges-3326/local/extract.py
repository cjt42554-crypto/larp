import argparse
from pathlib import Path
import subprocess
import tempfile


REF = "6bf24d1fb2da9621ddd9af4710727e5f2d2781ae"
SENDPREP = "crates/larp-gpu/src/host/sendprep.rs"
HOST = "crates/larp-gpu/src/host.rs"
PATCHES = ["planner-stop.patch", "add-batching-and-tests.patch", "conditional-reads.patch"]
PREFIX_END = "/// Whether `[from, to)` of `copy`"


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected one match for {old!r}")
    return text.replace(old, new)


def section(text, start, stop):
    at = text.index(start)
    return text[at : text.index(stop, at)]


def git_show(repo, file):
    return subprocess.check_output(["git", "-C", str(repo), "show", f"{REF}:{file}"], text=True)


def conditional_from_patches(source, assets, out):
    with tempfile.TemporaryDirectory(dir=out) as isolated:
        dest = Path(isolated) / SENDPREP
        dest.parent.mkdir(parents=True)
        dest.write_text(source)
        for name in PATCHES:
            subprocess.run(["patch", "--batch", "--fuzz=0", "--silent", "-p1", "-i", str(assets / name)], cwd=isolated, check=True)
        return dest.read_text()


def mutate(text, name):
    if name == "ignore-owner-boundary":
        return replace_once(text, "next.0 != last.0 || next.1 > last.2", "next.1 > last.2")
    if name == "erase-owner-id":
        return replace_once(text, "self.by_copy.push((owner, a, b))", "self.by_copy.push((0, a, b))")
    if name == "split-adjacent-addresses":
        return replace_once(text, "if next.0 > last.1", "if next.0 >= last.1")
    if name == "split-adjacent-owner-ranges":
        return replace_once(text, "next.1 > last.2", "next.1 >= last.2")
    if name == "update-discarded-entry":
        return replace_once(text, "last.1 = last.1.max(next.1);", "next.1 = last.1.max(next.1);")
    if name == "admit-empty-owner-ranges":
        return replace_once(text, "if a < b {", "if a <= b {")
    return text


def planner_module(label, source):
    constants = section(source, "const PARTS:", "const K_REFRESH:")
    planner = section(source, "#[derive(Default)]\nstruct Prefix", "/// Cheap zero-allocation")
    tests = source[source.index("#[cfg(test)]\nmod tests {") :]
    impl = section(planner, "impl Prefix {", PREFIX_END)
    take = next(line for line in impl.splitlines(keepends=True) if "fn take(" in line)
    metric_caps = "[self.written.capacity(), self.by_copy.capacity(), self.read.capacity(), self.non_carded_refreshes.capacity()]"
    updated = replace_once(impl, take, take + "        #[cfg(join_metrics)]\n" + f"        super::metrics::begin({metric_caps});\n")
    for field, index in (("written", 0), ("by_copy", 1), ("read", 2)):
        fn = "join_copy_ranges" if field == "by_copy" else "join_ranges"
        site = next((line for line in updated.splitlines(keepends=True) if f"super::{fn}(&mut self.{field}," in line), None)
        if site is not None:
            indent = site[:len(site) - len(site.lstrip())]
            updated = replace_once(updated, site, indent + "#[cfg(join_metrics)]\n" + indent + f"super::metrics::stage({index});\n" + site)
    if label == "inplace":
        before_merge = "        if need_reads {\n            merge(&mut self.read);\n"
        updated = replace_once(
            updated, before_merge,
            "        #[cfg(join_metrics)]\n"
            + f"        super::metrics::in_place({metric_caps}, [self.written.len(), self.by_copy.len(), self.read.len()], need_reads);\n"
            + before_merge,
        )
    updated = replace_once(updated, "    }\n}\n\n", "        #[cfg(join_metrics)]\n" + f"        super::metrics::end({metric_caps});\n" + "    }\n}\n\n")
    planner = replace_once(planner, impl, updated)
    planner = replace_once(planner, "fn plan_bounds(", "pub(super) fn plan_bounds(")
    accept = "        if is_cut_safe(&prefix, "
    planner = replace_once(
        planner, accept,
        "        #[cfg(test)]\n"
        "        super::record_attempt(j, &prefix.written, &prefix.by_copy, &prefix.read, &prefix.non_carded_refreshes);\n"
        + accept,
    )
    replay = """
#[cfg(test)]
pub(super) fn replay(sums: &[Summary], boundaries: &[usize]) {
    let mut prefix = Prefix::default();
    let mut from = 0;
    for &j in boundaries {
        METHOD
        super::record_attempt(j, &prefix.written, &prefix.by_copy, &prefix.read, &prefix.non_carded_refreshes);
        from = j;
    }
}
""".replace("METHOD", "for s in &sums[from..j] { prefix.take(s); }" if label == "upstream" else "prefix.take(&sums[from..j], &sums[j..]);")
    return (
        f"\nmod {label} {{\n"
        "use super::{K_REFRESH, Summary};\n"
        "#[cfg(test)]\nuse super::{K_COPY, page_align};\n"
        + constants + planner + tests + replay + "}\n"
    )


def main():
    cli = argparse.ArgumentParser(description="Compare the prefix-local dedup with both exact references")
    cli.add_argument("repo", type=Path)
    cli.add_argument("assets", type=Path, help="directory with release probe patch series and in-place.rs")
    cli.add_argument("out", type=Path)
    cli.add_argument("--mutation", choices=["ignore-owner-boundary", "erase-owner-id", "split-adjacent-addresses", "split-adjacent-owner-ranges", "update-discarded-entry", "admit-empty-owner-ranges"])
    args = cli.parse_args()
    assets = args.assets.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    baseline = git_show(args.repo, SENDPREP)
    conditional = conditional_from_patches(baseline, assets, args.out)
    original_impl = section(conditional, "impl Prefix {", PREFIX_END)
    local_impl = replace_once((assets / "in-place.rs").read_text(), "fn inline_ranges(", "fn take(") + "\n"
    local = replace_once(conditional, original_impl, mutate(local_impl, args.mutation))

    helpers = section(git_show(args.repo, HOST), "fn touches(ranges:", "/// Whether anything is in the air.")
    end_join = "    *ranges = out;\n"
    assert helpers.count(end_join) == 2
    helpers = helpers.replace(end_join, "    #[cfg(join_metrics)]\n    crate::metrics::output(ranges.len(), ranges.capacity(), out.capacity());\n" + end_join)
    summary = section(baseline, "const K_REFRESH:", "#[derive(Default)]\nstruct Prefix").replace("super::", "crate::")
    (args.out / "generated.rs").write_text(
        helpers + summary + planner_module("upstream", baseline)
        + planner_module("conditional", conditional) + planner_module("inplace", local)
    )


if __name__ == "__main__":
    main()
