"""Read a hardware fixture capture and verify production reporter coverage."""
import argparse
from pathlib import Path
import re

from dispatch_report import compare, read_capture

EXPECTED = {
    # Recorded calls, exported pairs, capacity, allocation, clock, abandonment, repeat.
    "full": (266, 266, 0, 0, 0, 0, 0),
    "overflow": (272, 266, 6, 0, 0, 0, 0),
    "unavailable": (22, 0, 0, 12, 10, 0, 0),
    "replay": (24, 10, 0, 0, 0, 14, 14),
}
HEADER = ("adapter", "case", "reports", "observed", "exported", "capacity_lost",
          "allocation_lost", "clock_lost", "abandoned", "repeats", "pending",
          "positive", "graphics_hz", "compute_hz", "comparable_shapes")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(path, mode):
    text = path.read_text(encoding="utf-8", errors="replace")
    adapters = re.findall(r"^(?:test [^\r\n]* \.\.\. )?ADAPTER ([0-9a-f]{4}:[0-9a-f]{4})$", text, re.M)
    require(len(adapters) == 1, "expected exactly one adapter")
    require("test result: ok. 1 passed; 0 failed;" in text, "one hardware test must pass")
    captured = read_capture(text.splitlines())
    program, windows = captured
    require(program == "0aa7934094794dbf", "unexpected program marker")
    require(len(windows) == (10 if mode == "replay" else 8), "incorrect report count")
    last = windows[-1].totals
    status_keys = ("observed", "controls", "exported", "capacity_lost", "abandoned",
                   "allocation_lost", "clock_lost", "pending", "repeats")
    expected_status = f"HARDWARE_OK scenario={mode.title()} " + " ".join(
        f"{k}={4 if k == 'controls' else last[k]}" for k in status_keys
    )
    require([line for line in text.splitlines() if line.startswith("HARDWARE_OK ")]
            == [expected_status], "inconsistent final coverage")
    fields = HEADER[3:10]
    require(tuple(last[k] for k in fields) == EXPECTED[mode], "unexpected accounting")
    require(last["pending"] == last["invalid"] == last["export_lost"] == 0, "unfinished capture")
    clocks = {}
    positive = 0
    results = re.findall(
        r"^RESULT (graphics|compute) (\d+) (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)$",
        text, re.M,
    )
    require(len(results) == 4, "expected two recordings on each queue")
    for index, record in enumerate(results):
        queue, *values = record
        turn, count, pairs, lost, live, hz, allocations = map(int, values)
        require(queue == ("graphics" if index < 2 else "compute"), "queue order changed")
        require(turn == index % 2 and count == pairs + lost, "inconsistent recording")
        require(allocations == int(turn == 0 or mode == "unavailable"), "unexpected allocation")
        require(hz > 0 and clocks.setdefault(queue, hz) == hz, "inconsistent queue clock")
        start = (index // 2) * (5 if mode == "replay" else 4)
        start += turn * (3 if mode == "replay" else 2)
        before, after = windows[start:start + 2]
        require(not before.rows and len(after.rows) == pairs, "rows exported at the wrong time")
        require(before.totals["pending"] == (0 if mode == "unavailable" and not turn
                else min(count, 128)), "incorrect pending count")
        require(after.totals["pending"] == 0, "recording still pending after the fence")
        for i, row in enumerate(after.rows):
            expected = (1 + i % 4, 1 + (i // 4) % 3, 1 + (i // 12) % 2)
            require((row.queue, row.groups, row.hertz) == (queue, expected, hz),
                    "unexpected queue, dimensions or frequency")
        require(live == sum(row.end > row.begin for row in after.rows), "tick pair mismatch")
        positive += live
        if mode == "replay" and not turn:
            repeated = windows[start + 2]
            require(not after.rows and after.totals == repeated.totals and not repeated.rows,
                    "a later callback changed repeated-recording coverage")
            for key in ("abandoned", "repeats"):
                require(after.totals[key] - before.totals[key] == count,
                        "discard not visible on first callback")
    result = compare(captured, captured)
    clean = mode == "full"
    require(result["a"]["complete_accounting"] == clean, "incorrect completeness")
    require(result["comparable_shapes"] == (48 if clean else 0), "incorrect shape count")
    if not clean:
        for shape in result["shapes"]:
            require(shape["delta_withheld"] == "incomplete_accounting", "missing loss guard")
            for delta in shape["delta"].values():
                require(all(v is None for v in delta.values()), "unexpected delta")
    return (adapters[0], mode, len(windows), *(last[k] for k in fields), last["pending"],
            positive, clocks["graphics"], clocks["compute"], result["comparable_shapes"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=EXPECTED)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    values = verify(args.capture, args.scenario)
    print(*HEADER, sep="\t")
    print(*values, sep="\t")
