#!/usr/bin/env python3
"""Prepare a test-only control for the cost decision, for the synthetic workloads only."""

import sys
from pathlib import Path


def overlay(root, dest):
    rel = Path("crates/larp-shader/src/emit/lower/first.rs")
    path = dest / rel
    path.parent.mkdir(exist_ok=False, parents=True)
    s = (root / rel).read_text()
    line = "if cost.depth < if loads { 4 } else { 2 } {"
    assert s.count(line) == 1
    # Keep the original domain and the group UAV fence. Relax only the cost threshold.
    path.write_text(
        s.replace(
            line,
            """if cost.depth == 0
                        || insts.iter().filter(|i| i.name() == "v_readfirstlane_b32").nth(1).is_none()
                    {""",
        )
    )


if __name__ == "__main__":
    overlay(*map(Path, sys.argv[1:]))
