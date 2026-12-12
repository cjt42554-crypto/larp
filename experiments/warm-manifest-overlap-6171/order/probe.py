#!/usr/bin/env python3
"""Audit pinned manifest merges in a disposable Git object directory."""

import argparse
import csv
import os
import re
import subprocess
import sys
from itertools import combinations, permutations, product
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple


MAIN = "35746f06691f80007b0e9f7753aaadeacc196983"
LARGE = ("5928", "5926", "5983")
SMALL = ("6192", "6194")
MANIFEST = "crates/larp-gpu/src/pipeline/manifest.rs"
BUILD = "crates/larp-gpu/build.rs"
OID = re.compile(r"[0-9a-f]{40}")
LIMIT = 20 * 1024 * 1024


class Merge(NamedTuple):
    state: str
    tree: str
    detail: str


def load_pins(path):
    pins = {"main": MAIN}
    for line in path.read_text(encoding="utf-8").splitlines():
        label, sha, _ = line.split(maxsplit=2)
        if label in pins or not OID.fullmatch(sha):
            raise ValueError(f"Invalid pin for {label}")
        pins[label] = sha
    if set(pins) != {"main", *LARGE, *SMALL}:
        raise ValueError("Expected the five pinned manifest queue changes")
    return {label: pins[label] for label in ("main", *LARGE, *SMALL)}


def audit(repository, pins_file, out):
    pins = load_pins(pins_file)
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0")

    def run(*args):
        return subprocess.run(["git", "-C", repository, *args], env=env,
                              capture_output=True, text=True, check=False)

    def git(*args):
        result = run(*args)
        if result.returncode:
            raise ValueError(f"git {args[0]} failed\n{result.stderr}")
        return result.stdout.strip()

    def merge(left, right):
        result = run("-c", "merge.conflictStyle=zdiff3", "merge-tree", "--write-tree",
                     "--name-only", "--no-messages", left, right)
        output = result.stdout.strip().splitlines()
        if result.returncode in (0, 1) and output and OID.fullmatch(output[0]):
            state = "clean" if result.returncode == 0 else "conflict"
            return Merge(state, output[0], ", ".join(output[1:]) or "-")
        missing = re.search(r"could not fetch ([0-9a-f]+)", result.stderr)
        if missing:
            return Merge("missing-object", "", missing[1])
        raise ValueError(f"git merge-tree failed\n{result.stderr}")

    out.writerow(("check", "input", "state", "oid", "detail"))
    for label, sha in pins.items():
        out.writerow(("parents", label, "pinned", sha, git("show", "-s", "--format=%P", sha)))
    objects = git("rev-parse", "--path-format=absolute", "--git-path", "objects")

    with TemporaryDirectory(prefix=".merge-objects-", dir=Path(__file__).resolve().parent) as scratch:
        env.update(
            GIT_OBJECT_DIRECTORY=scratch, GIT_ALTERNATE_OBJECT_DIRECTORIES=objects,
            GIT_AUTHOR_NAME="Manifest review", GIT_AUTHOR_EMAIL="review@example.invalid",
            GIT_COMMITTER_NAME="Manifest review", GIT_COMMITTER_EMAIL="review@example.invalid",
            GIT_AUTHOR_DATE="2000-01-01T00:00:00Z", GIT_COMMITTER_DATE="2000-01-01T00:00:00Z",
        )
        raw = {}
        for a, b in combinations(pins, 2):
            left, right = pins[a], pins[b]
            bases = git("merge-base", "--all", left, right).splitlines()
            ancestry = a if left in bases else (b if right in bases else "neither")
            label = f"{a}+{b}"
            out.writerow(("merge-bases", label, ancestry, "", ",".join(sorted(bases))))
            result = raw[a, b] = merge(left, right)
            out.writerow(("direct-merge", label, *result))

        # GitHub squash history keeps the existing main parent only.
        # Try each large or small ordering until the first unresolved step.
        sequences = [
            *permutations(LARGE), *permutations(SMALL),
            *product(LARGE, SMALL), *product(SMALL, LARGE),
        ]
        landed = {(): MAIN}
        steps = {}
        for order in sequences:
            for length in range(1, len(order) + 1):
                prefix = order[:length]
                if prefix in steps:
                    if steps[prefix].state != "clean":
                        break
                    continue
                parent = landed[prefix[:-1]]
                label = "+".join(prefix)
                result = steps[prefix] = merge(parent, pins[prefix[-1]])
                out.writerow(("squash-step", label, *result))
                if result.state != "clean":
                    break
                landed[prefix] = git("-c", "commit.gpgSign=false", "commit-tree",
                                     result.tree, "-p", parent, "-m", f"Trial {label}")

        def source(order, path):
            result = steps[order]
            if result.state != "clean":
                raise ValueError(f"Expected a clean tree for {order}")
            return git("show", f"{result.tree}:{path}")

        alias = source(("5983", "6192"), MANIFEST)
        arena = source(("5983", "6194"), MANIFEST)
        for label, text, name, production_input in (
            ("5983+6192", alias, "changing_runtime_knobs_reuses_the_warm_manifest", "LARP_ALIAS_SHARE"),
            ("5983+6194", arena, "the_arena_keep_switch_keeps_the_warm_manifest", "LARP_ARENA_KEEP"),
        ):
            out.writerow(("source", label, "v2" if 'b"VICMAN02"' in text else "other",
                          "", "The merged manifest's magic"))
            function = re.search(rf"(?ms)^    fn {name}\(\) \{{.*?^    \}}", text)
            if function is None or production_input not in function[0]:
                raise ValueError(f"Missing regression fixture or case for {label}")
            v2_encoder = "Vec<([u8; 16], [u8; SCOPE], [u8; 16])>" in text
            fixture = function[0]
            v1_test = "vec![(name(1), name(2))]" in fixture and "Some(&name(2))" in fixture
            v2_test = (
                "vec![(name(1), [4u8; SCOPE], name(2))]" in fixture
                and "Some(&([4u8; SCOPE], name(2)))" in fixture
            )
            if v2_encoder and (v1_test or v2_test):
                state = "v1-fixture-in-v2" if v1_test else "v2-fixture"
            else:
                state = "unexpected"
            out.writerow(("source", label, state, "", name))

        for label in LARGE:
            text = source((label,), BUILD)
            scan = "vars_os" if "features: Vec<String> = std::env::vars_os()" in text else "vars"
            out.writerow(("source", f"main+{label}", scan, "", BUILD))
        raw_v2 = raw["5928", "5983"]
        if raw_v2.state == "clean":
            text = git("show", f"{raw_v2.tree}:{MANIFEST}")
            state = "per-entry-v2" if "fn entry_scope" in text and 'b"VICMAN02"' in text else "unexpected"
            out.writerow(("source", "5928+5983", state, raw_v2.tree, MANIFEST))

        used = sum(path.stat().st_size for path in Path(scratch).rglob("*") if path.is_file())
        if used >= LIMIT:
            raise ValueError("Temporary object data exceeded the review budget")
        print(f"Temporary Git object data used {used} bytes.", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="Existing local Git repository")
    parser.add_argument("pins", type=Path, help="The five pinned changes")
    args = parser.parse_args()
    try:
        audit(args.repo.resolve(), args.pins, csv.writer(sys.stdout, delimiter="\t", lineterminator="\n"))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
