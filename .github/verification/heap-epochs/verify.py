"""Require the actual heap/driver ordering and the seven in-tree tests."""
import argparse
from pathlib import Path
import re

LOG_EVENTS = (
    "DRIVER begin seed Heap",
    "DRIVER end seed hr=00000000 object=true",
    "LEASE seed heap=0 offset=0",
    "LEASE fill-seed heap=0 offset=33554432",
    "LEASE fill-seed heap=0 offset=67108864",
    "LEASE fill-seed heap=0 offset=100663296",
    "DRIVER begin old-oom OutOfMemory",
    "DRIVER begin old-success Heap",
    "DRIVER begin initial-oom OutOfMemory",
    "DRIVER end initial-oom hr=8007000e object=false",
    "LEASE initial-oom none",
    "DRIVER begin first-retry-oom OutOfMemory",
    "DRIVER end first-retry-oom hr=8007000e object=false",
    "LEASE first-retry-oom none",
    "DRIVER end old-oom hr=8007000e object=false",
    "LEASE old-oom none",
    "STATE cooling-2 due=2000ms",
    "LEASE reuse-cooling heap=0 offset=100663296",
    "LEASE one-ms-before-due none",
    "DRIVER begin active-retry Heap",
    "LEASE reuse-retrying heap=0 offset=100663296",
    "DRIVER end old-success hr=00000000 object=true",
    "LEASE old-success heap=1 offset=0",
    "LEASE fill-old-success heap=1 offset=33554432",
    "LEASE fill-old-success heap=1 offset=67108864",
    "LEASE fill-old-success heap=1 offset=100663296",
    "LEASE other-growth-while-retrying none",
    "STATE retrying-2",
    "DRIVER end active-retry hr=00000000 object=true",
    "LEASE active-retry heap=2 offset=0",
    "STATE ready-2",
    "TEARDOWN held=0",
)
DEVICE = "DEVICE 1414:008c software=true"
MARKERS = ("DRIVER ", "LEASE ", "STATE ", "TEARDOWN ")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("unit_log", type=Path)
    parser.add_argument("warp_log", type=Path)
    args = parser.parse_args()
    unit = args.unit_log.read_text(encoding="utf-8-sig")
    assert "test result: ok. 7 passed; 0 failed; 0 ignored" in unit
    assert re.search(r"^test heaps::tests::a_freed_range_bypasses_growth_during_cooldown_and_retry \.\.\. ok$", unit, re.M)
    warp = args.warp_log.read_text(encoding="utf-8-sig")
    assert "test result: ok. 1 passed; 0 failed; 0 ignored" in warp
    assert warp.count(DEVICE) == warp.count("NATIVE_WINDOWS true") == 1
    actual = tuple(line for line in warp.splitlines() if line.startswith(MARKERS))
    assert actual == LOG_EVENTS, (actual, LOG_EVENTS)
    print("Seven in-tree tests and all 32 ordered native WARP events verified.")


if __name__ == "__main__":
    main()
