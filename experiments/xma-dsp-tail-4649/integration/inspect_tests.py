#!/usr/bin/env python3
"""Check DSP integration output and extract numeric results from the XMA fixture."""
import csv
import math
from pathlib import Path
import re
import sys

pattern = re.compile(
    r"e2e_xma_parity n=\s*(\d+) sparse=(true|false)\s*:\s*peak=(\S+) \(rel ([^\)]+)\), "
    r"rms=(\S+) \(rel ([^,]+), SNR=([0-9.]+) dB\)"
)
expected = [(12, False), (64, False), (257, False), (257, True), (1024, False), (6000, False)]


def inspect(root):
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(("source", "partitions", "sparse", "peak", "relative_peak", "rms", "relative_rms", "snr_db"))
    for arm in ("original", "head", "rebased"):
        text = (root / f"{arm}-larp-hle.log").read_text(errors="replace")
        cases = re.findall(r"^test modules::dsp::(\S+) \.\.\.", text, re.M)
        count = 15 if arm == "original" else 16
        if len(set(cases)) != count or len(cases) != count:
            raise ValueError(f"unexpected DSP test count for {arm}")
        if "bench_convolution_us_per_block ... ignored," not in text or "\n    modules::dsp::" in text:
            raise ValueError(f"unexpected DSP test status for {arm}")
        if not re.search(r"^test result: ok\.", text, re.M):
            if arm != "head" or "\n    modules::xgamesave::crash_tests::a_kept_blob_past_the_link_limit_is_copied" not in text:
                raise ValueError(f"unexpected failing test on {arm}")
            if "which allows 1024 links to a file: ()" not in text or "; 1 failed;" not in text:
                raise ValueError("different NTFS test outcome")
        rows = pattern.findall(text)
        sizes = [(int(row[0]), row[1] == "true") for row in rows]
        if sizes != ([] if arm == "original" else expected):
            raise ValueError(f"unexpected fixture matrix on {arm}")
        for row in rows:
            if not all(math.isfinite(float(x)) and float(x) >= 0 for x in row[2:]):
                raise ValueError(f"invalid measurement on {arm}")
            if float(row[3]) > 5e-5 or float(row[5]) > 2e-5:
                raise ValueError(f"threshold exceeded on {arm}")
            writer.writerow((arm, *row))


if __name__ == "__main__":
    inspect(Path(sys.argv[1]))
