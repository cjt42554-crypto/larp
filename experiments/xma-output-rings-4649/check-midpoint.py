#!/usr/bin/env python3
"""Cross-check the HLE worker against the standalone Windows GNU harness."""

import argparse
import csv
import hashlib
from pathlib import Path
import re

STANDALONE = ("145c1169", "06e452d9", "f21a0d60", "4649-preserve-pcm")
ARMS = (*STANDALONE, "buffered", "combined", "signed-4649", "signed-2818")
PIN = STANDALONE[0]


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def pcm_away(word):
    """Scale a finite normal binary32 mantissa by 2^15, round and saturate."""
    value = int(word, 16)
    fraction = value & 0x7fffff
    exponent = (value >> 23) & 255
    assert exponent != 255
    if exponent == 0:
        return 0
    mantissa = fraction | (1 << 23)
    shift = 127 + 23 - 15 - exponent
    if shift > 0:
        magnitude = (mantissa + (1 << (shift - 1))) >> shift
    else:
        magnitude = mantissa << -shift
    return max(-32768, min(32767, -magnitude if value >> 31 else magnitude))


def read(folder, arm, mode):
    log = (folder / arm / f"{mode}.log").read_text()
    assert re.findall(r"^test result: ok\. (\d+) passed; (\d+) failed;", log, re.M) == [("1", "0")]
    receipts = re.findall(r"first_rc=(\d+) second_rc=(\d+) worker_rc=(\d+) frames=(\d+) compared_pcm_lanes=(\d+)", log)
    assert receipts == [(str(mode), str((mode + 1) % 4), "0", "4", "4096")], (arm, mode, receipts)
    capture = folder / arm / f"{mode}.tsv"
    with capture.open(newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    assert len(rows) == 4096
    values = []
    for i, row in enumerate(rows):
        voice, offset = divmod(i, 2048)
        frame, lane = divmod(offset, 1024)
        keys = ("voice", "frame", "lane", "caller_rc", "worker_rc")
        assert tuple(int(row[k]) for k in keys) == (voice, frame + 1, lane, (mode + voice) % 4, 0)
        assert re.fullmatch("[0-9a-f]{8}", row["float_bits"])
        values.append((row["float_bits"], int(row["pcm"])))
    assert values[:2048] == values[2048:]
    return values, digest(capture)


def main(hle, report, standalone):
    report.mkdir(parents=True, exist_ok=True)
    reference = None
    with (report / "processes.tsv").open("w", newline="") as out:
        emit = csv.writer(out, delimiter="\t", lineterminator="\n")
        emit.writerow(("arm", "caller_rc", "worker_rc", "ring_words", "away_diffs",
                       "frame1_lane651", "same_as_standalone", "source_sha256",
                       "test_exe_sha256", "readback_sha256"))
        for arm in ARMS:
            exe_sha = (hle / "receipts" / arm / "executable.sha256").read_text().split()[0]
            assert re.fullmatch("[0-9a-f]{64}", exe_sha)
            source = digest(hle / "arms" / (arm + ".rs"))
            for mode in range(4):
                values, fingerprint = read(hle, arm, mode)
                status = "n/a"
                if standalone and arm in STANDALONE:
                    assert (values, fingerprint) == read(standalone, arm, mode)
                    status = "yes"
                if reference is None:
                    reference = values
                assert all(a[0] == b[0] for a, b in zip(reference, values))
                errors = [(i, pcm_away(w), x) for i, (w, x) in enumerate(values) if pcm_away(w) != x]
                expected = [(651, 641, 640), (2048+651, 641, 640)] if arm == "f21a0d60" else []
                assert errors == expected, (arm, mode, len(errors), errors[:3])
                assert values[651] == ("3ca02000", 640 if expected else 641)
                emit.writerow((arm, mode, 0, len(values), len(errors), values[651][1],
                               status, source, exe_sha, fingerprint))
    print("Verified 32 HLE processes and 131,072 PCM words")
    if standalone:
        print("Verified 16 matching standalone Windows GNU processes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hle", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--standalone", type=Path)
    args = parser.parse_args()
    main(args.hle, args.report, args.standalone)
