import argparse
import csv
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


PARENT = "80f1aad68e17f09d46f2bdb71d6b377487f1c9d1"
SENDPREP = "crates/larp-gpu/src/host/sendprep.rs"
ROOT = Path(__file__).resolve().parent
RUN_GUARD = "        let safe = if rest.iter().any(|s| s.run) {\n            false\n"
TEST = "checks_the_full_prefix_after_three_run_rejections"
SERIES = {
    "baseline": (),
    "envelope": ("adjacent-envelope.patch",),
    "deferred": ("defer-prefix.patch",),
    "combined": ("adjacent-envelope.patch", "defer-prefix.patch"),
}
EXPECTED = {
    "envelope": "b637069f80fcd786c00a6314192630a6ef8a56147baa0ff7152e75ab2d701435",
    "deferred": "c8a9e256e9273278c2080ee49463161adff2af143cf3036e10def3de541a88ca",
    "combined": "c2ca3d8442f39f1f04f317851ee3d181d85225cb91f27b5f2ec0699edcf40f4d",
}
MUTATIONS = (
    ("advance-skipped-frontier", RUN_GUARD, RUN_GUARD.replace("            false", "            prefix_end = j;\n            false"),
     "{arm}::tests::" + TEST, "reader 0"),
    ("omit-last-recovered-list", "prefix.take(&sums[prefix_end..j], rest);", "prefix.take(&sums[prefix_end..j - 1], rest);",
     "{arm}::tests::" + TEST, "reader 6"),
    ("stop-at-first-run", RUN_GUARD, RUN_GUARD.replace("            false", "            break;"),
     "{arm}::tests::" + TEST, "left: [0, 8]"),
    ("do-not-count-run-rejection", RUN_GUARD, RUN_GUARD.replace("            false", "            continue;"),
     "four_run_rejections_exhaust_the_attempt_budget", "four Run rejections {arm} bounds"),
)


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected one occurrence of {old!r}")
    return text.replace(old, new)


def section(text, start, stop):
    first = text.index(start)
    return text[first:text.index(stop, first)]


def source(repo, path):
    return subprocess.check_output(
        ["git", "-C", str(repo), "show", f"{PARENT}:{path}"],
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
    )


def patch(scratch, name):
    subprocess.run(["patch", "--batch", "--fuzz=0", "--silent", "-p1", "-i", str(ROOT / name)], cwd=scratch, check=True)


def planner_module(label, text):
    constants = section(text, "const PARTS:", "const K_REFRESH:")
    planner = section(text, "#[derive(Default)]\nstruct Prefix", "/// Cheap zero-allocation")
    tests = text[text.index("#[cfg(test)]\nmod tests {"):]
    plan = planner[planner.index("fn plan_bounds("):]
    plan = replace_once(plan, "fn plan_bounds(", "pub(super) fn plan_bounds(")
    plan = replace_once(plan, "        let rest = &sums[j..];\n", "        let rest = &sums[j..];\n        let mut merged = None;\n")
    take = re.search(r"(?m)^([ ]+)prefix\.take\(&sums\[prefix_end\.\.j(?: - 1)?\], rest\);$", plan)
    if take is None:
        raise ValueError(f"Cannot find production prefix take in {label}")
    plan = replace_once(plan, take[0], take[1] + "merged = Some((prefix_end, j));\n" + take[0])
    if label in ("baseline", "envelope"):
        plan = replace_once(plan, "        if is_cut_safe(&prefix, rest) {", "        let safe = is_cut_safe(&prefix, rest);\n        if safe {")
    plan = replace_once(plan, "        if safe {", (
        "        super::record_attempt(j, safe, prefix_end, merged, &prefix.written, &prefix.by_copy, &prefix.read, &prefix.non_carded_refreshes);\n"
        "        if safe {"
    ))
    replay = """
pub(super) fn replay(sums: &[Summary], boundaries: &[usize]) {
    let mut prefix = Prefix::default();
    let mut from = 0;
    for &j in boundaries {
        prefix.take(&sums[from..j], &sums[j..]);
        super::record_attempt(j, is_cut_safe(&prefix, &sums[j..]), j, Some((from, j)), &prefix.written, &prefix.by_copy, &prefix.read, &prefix.non_carded_refreshes);
        from = j;
    }
}
"""
    return (
        f"\nmod {label} {{\n"
        "use super::{K_COPY, K_REFRESH, Summary, page_align};\n"
        + constants + planner[:planner.index("fn plan_bounds(")] + plan + tests + replay + "}\n"
    )


def build(scratch, rustc, pin, common, variants):
    (scratch / "generated.rs").write_text(common + "".join(planner_module(name, text) for name, text in variants.items()))
    exe = scratch / "checks"
    subprocess.run([
        *pin, rustc, "--edition=2024", "--test", "-O", "-C", "overflow-checks=yes", "-C", "strip=symbols",
        "-A", "dead_code", "-A", "unused_assignments", str(scratch / "probe.rs"), "-o", str(exe),
    ], cwd=scratch, env={**os.environ, "TMPDIR": str(scratch)}, check=True)
    return [*pin, str(exe), "--test-threads=1", "--nocapture", "--color", "never"]


def run(command):
    return subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def write_tsv(file, rows):
    with file.open("w", newline="") as stream:
        csv.writer(stream, delimiter="\t", lineterminator="\n").writerows(rows)


def main():
    args = argparse.ArgumentParser(description="Check the production retry patches on their pinned parent")
    args.add_argument("repo", type=Path, help="local Git repository containing the parent commit")
    args.add_argument("output", type=Path, help="directory for compact TSV results")
    args.add_argument("--cpu", type=int, help="optional Linux CPU to pin through taskset")
    args.add_argument("--rustc", default=os.environ.get("RUSTC", "rustc"))
    cli = args.parse_args()
    pin = [] if cli.cpu is None else ["taskset", "-c", str(cli.cpu)]
    rustc = shutil.which(cli.rustc)
    if rustc is None:
        raise ValueError(f"Cannot find Rust compiler {cli.rustc!r}")
    rustc = str(Path(rustc).absolute())
    cli.output.mkdir(parents=True, exist_ok=True)
    baseline = source(cli.repo, SENDPREP)
    host = source(cli.repo, "crates/larp-gpu/src/host.rs").decode()
    common = section(host, "fn touches(ranges:", "/// `ranges` with `more`") + section(baseline.decode(), "const K_REFRESH:", "fn summary(")
    mutations = [["arm", "mutation", "result", "target_test"]]
    identities = [["arm", "parent", "sha256_before_test_overlay"]]
    coverage = [["arm", "boundary_vectors", "split_cases", "candidate_decisions", "skipped_prefix_takes", "checked_suffix_write_queries"]]

    with tempfile.TemporaryDirectory(dir=cli.output) as work:
        scratch = Path(work).resolve()
        for name in ("probe.rs", "oracle.rs"):
            shutil.copyfile(ROOT / name, scratch / name)
        dest = scratch / SENDPREP
        dest.parent.mkdir(parents=True)
        variants = {}
        for arm, patches in SERIES.items():
            dest.write_bytes(baseline)
            for patch_name in patches:
                patch(scratch, patch_name)
            digest = hashlib.sha256(dest.read_bytes()).hexdigest()
            if arm in EXPECTED and digest != EXPECTED[arm]:
                raise ValueError(f"{arm} source differs from the timed HostList variant")
            identities.append([arm, PARENT, digest])
            patch(scratch, "three-run-retries-test.patch")
            variants[arm] = dest.read_text()

        result = run(build(scratch, rustc, pin, common, variants))
        if result.returncode:
            raise SystemExit(result.stdout)
        passed = re.search(r"test result: ok\. (\d+) passed; 0 failed;", result.stdout)
        bitmap = re.search(r"BITMAP\t(\d+)\t(\d+)", result.stdout)
        if not (passed and bitmap):
            raise ValueError("Could not read suite and bitmap coverage")
        rows = re.findall(r"COVERAGE\t(\w+)\t(\d+)\t(\d+)\t(\d+)\t(\d+)\t(\d+)", result.stdout)
        if [row[0] for row in rows] != list(SERIES):
            raise ValueError("Missing coverage rows")
        for arm, count, split, attempts, skipped, queries in rows:
            if (count, split, attempts) != ("4096", "371", "14217"):
                raise ValueError(f"Unexpected corpus coverage for {arm}")
            if f"test {arm}::tests::{TEST} ... ok" not in result.stdout:
                raise ValueError(f"The test-only production regression did not pass on {arm}")
            coverage.append([arm, count, split, attempts, skipped, queries])
        if rows[0][4:] != ("0", "348270") or rows[1][4:] != rows[0][4:] or rows[2][4:] != rows[3][4:]:
            raise ValueError("The four arms have inconsistent oracle coverage")

        for arm in ("deferred", "combined"):
            for name, old, new, target, expected in MUTATIONS:
                mutated = {**variants, arm: replace_once(variants[arm], old, new)}
                test = target.format(arm=arm)
                command = build(scratch, rustc, pin, common, mutated)
                failure = run(command + ["--exact", test])
                if failure.returncode == 0 or expected.format(arm=arm) not in failure.stdout:
                    raise SystemExit(f"{arm}: mutation {name} missed the expected failure\n{failure.stdout}")
                mutations.append([arm, name, "rejected", test])

    write_tsv(cli.output / "coverage.tsv", coverage)
    write_tsv(cli.output / "mutations.tsv", mutations)
    write_tsv(cli.output / "identities.tsv", identities)
    write_tsv(cli.output / "checks.tsv", [
        ["check", "result", "count"], ["tests", "passed", passed[1]],
        ["production_regression_arms", "passed", len(SERIES)],
        ["bitmap_cases", "matched", bitmap[1]], ["bitmap_checkpoints", "matched", bitmap[2]],
        ["arm_mutation_pairs", "rejected", len(mutations) - 1],
    ])
    print(f"{passed[1]} tests across four arms, 4096 boundary vectors, 14217 decisions per arm, {len(mutations) - 1} mutations")


if __name__ == "__main__":
    main()
