#!/usr/bin/env python3
"""Check actual confirmation state under missed modifier samples and focus changes."""

import argparse
from pathlib import Path

STAGES = ("release_before_first_poll", "before_focus_loss", "background_poll",
          "focus_return_enter_held", "simultaneous_pad_a")


def check(path: Path, expectation: str) -> None:
    lines = path.read_text().splitlines()
    if not any(line.startswith("test result: ok. 1 passed; 0 failed") for line in lines):
        raise SystemExit("Missing a passing isolated witness")
    records = {}
    for line in lines:
        if not line.startswith("EDGE "):
            continue
        _, w, stage, keys, mask, before, after, switches, borderless = line.split()
        if (w, stage) in records or before not in ("true", "false") or after not in ("true", "false"):
            raise SystemExit(f"Invalid edge row {line}")
        records[w, stage] = (keys, mask, before == "true", after == "true", int(switches), borderless == "true")
    wanted = {(w, s) for w in ("title", "presenter") for s in STAGES} | {("title", "not_fullscreen_target")}
    if set(records) != wanted:
        raise SystemExit("Window and stage coverage is incomplete")
    failures = []
    print("window\tstage\tkeys\tconfirm_mask\tpending_before\tpending_after\tswitches\tborderless")
    for (win, stage), data in records.items():
        print(win, stage, *data, sep="\t")
        if stage == "not_fullscreen_target":
            continue
        _, _, before, after, _, borderless = data
        if not before or borderless:
            failures.append(f"{win}/{stage}: invalid starting confirmation or display state")
        if stage == "simultaneous_pad_a" and after:
            failures.append(f"{win}/{stage}: A did not confirm")
        if expectation == "safe" and stage != "simultaneous_pad_a" and not after:
            failures.append(f"{win}/{stage}: a fullscreen shortcut confirmed the reset")
    if failures:
        raise SystemExit("\n".join(failures))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("log", type=Path)
    cli.add_argument("--expect", choices=("record", "safe"), default="record")
    args = cli.parse_args()
    check(args.log, args.expect)
