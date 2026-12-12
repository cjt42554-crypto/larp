#!/usr/bin/env python3
"""Check the actual F10 pending confirmation, independent of the raw key mask."""

import argparse
from dataclasses import dataclass
from pathlib import Path
import sys

EXPECT = {"baseline": (False, False), "mixed": (False, True), "safe": (True, True)}
STAGES = ("pending", "initial", "repeat", "alt_released", "released", "plain_enter", "pad_a")


@dataclass(frozen=True)
class State:
    keys: str
    actions: int
    pending: bool
    switches: int
    borderless: bool


def require(condition: bool, detail: str) -> None:
    if not condition:
        raise SystemExit(detail)


def check(path: Path, expectation: str, withheld: bool) -> None:
    log = path.read_text(encoding="utf-8")
    require("REVISION " in log and "test result: ok. 1 passed; 0 failed" in log,
            f"{path}: missing revision or passing libtest result")
    found = {"title": {}, "presenter": {}}
    for line in log.splitlines():
        if line.startswith("MENU "):
            _, window, stage, keys, mask, pending, switches, borderless = line.split()
            require(window in found and stage not in found[window], f"unexpected menu row {line}")
            found[window][stage] = State(keys, int(mask, 16), pending == "true",
                                         int(switches), borderless == "true")
    gamma = [line.split() for line in log.splitlines() if line.startswith("GAMMA ")]
    require(len(gamma) == 2 * len(STAGES), "missing stored option results")
    for i, (window, states) in enumerate(found.items()):
        for stage, state in states.items():
            require(["GAMMA", window, stage, str(state.pending).lower()] in gamma,
                    f"{window}/{stage}: saved gamma mismatch")
        require(tuple(states) == STAGES, f"{window}: missing or reordered menu observations")
        start = states["pending"]
        require(start.pending and start.borderless, f"{window}: reset confirmation setup failed")
        for stage in STAGES[1:]:
            state = states[stage]
            require(state.switches == start.switches + 1 and not state.borderless,
                    f"{window}/{stage}: expected a single switch to windowed mode")
            if expectation != "record" and stage in STAGES[1:5]:
                want = EXPECT[expectation][i]
                require(state.pending == want,
                        f"{window}/{stage}: expected pending={want}, observed {state.pending}")
        require(states["plain_enter"].keys == "0d" and not states["plain_enter"].pending,
                f"{window}: plain Enter did not confirm")
        require(states["pad_a"].actions & 0x10 != 0 and not states["pad_a"].pending,
                f"{window}: the controller A sample did not confirm")
        if withheld:
            require(f"EVENT fullscreen_menu_enter_up {window} " in log
                    and any(line.startswith(f"EVENT fullscreen_menu_enter_up {window} ") and
                            line.endswith(" withheld") for line in log.splitlines()),
                    f"{window}: fixture did not withhold Enter release")
        initial = states["initial"]
        print(f"{window}  reset_pending={str(initial.pending).lower()}  "
              f"keys={initial.keys}  confirm_mask={initial.actions:04x}  switches=1")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("log", type=Path)
    cli.add_argument("--expect", choices=["baseline", "mixed", "safe", "record"], default="record")
    cli.add_argument("--withheld", action="store_true")
    args = cli.parse_args()
    check(args.log, args.expect, args.withheld)
