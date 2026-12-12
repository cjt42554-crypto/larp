#!/usr/bin/env python3
"""Compare retained measured and rebuilt binaries and their input sources."""

from argparse import ArgumentParser
import csv
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import sys

from audit_xma_timing import ARMS, FIXTURES, file_hash, require


def executable_text(path):
    sections = subprocess.check_output(["readelf", "-SW", str(path)], text=True)
    matches = re.findall(r"\]\s+\.text\s+PROGBITS\s+[0-9a-f]+\s+([0-9a-f]+)\s+([0-9a-f]+)\s", sections)
    require(len(matches) == 1, "expected one executable text section")
    start, size = (int(hex_value, 16) for hex_value in matches[0])
    with path.open("rb") as source:
        source.seek(start)
        payload = source.read(size)
    require(len(payload) == size, "truncated executable text section")
    return size, sha256(payload).hexdigest()


def compare(timing, measured, rebuilt, launch_script, build_receipt):
    require(launch_script is None or re.search(
        r'full/compare\.py.*--build\s+signal/trial.*--blocks\s+20.*--rounds\s+6\b',
        launch_script.read_text(),
    ) is not None, "expected launch script selecting the measured build")
    if launch_script is not None:
        known_measured = launch_script.parent / "signal/trial"
        require(known_measured.resolve() == measured.resolve(), "launcher selects a different build")
    declared = {}
    if build_receipt is not None:
        for record in build_receipt.read_text().splitlines():
            match = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9-]+)", record)
            require(match is not None, "unexpected build receipt record")
            digest, arm = match.groups()
            require(arm not in declared, "duplicate build receipt")
            declared[arm] = digest
        require(set(declared) == set(ARMS), "incomplete measured build receipt")
    for fixture in FIXTURES:
        data = bytes.fromhex((timing / f"{fixture}.hex").read_text())
        for arm in (measured, rebuilt):
            require(data == (arm / "fixtures" / f"{fixture}.bin").read_bytes(),
                    f"fixture changed in {fixture}")
    for arm in ARMS:
        paths = ("crates/larp-formats/src/xma.rs", "crates/larp-formats/src/xma/tables.rs",
                 "crates/larp-hle/src/modules/audio.rs", "crates/larp-hle/src/modules/voicebench.rs",
                 "tools/audio-tests/Cargo.lock")
        for file in paths:
            require((measured / arm / file).read_bytes() == (rebuilt / arm / file).read_bytes(),
                    f"build inputs differ for {arm}/{file}")
        require((measured / arm / paths[3]).read_bytes() == (timing / "voicebench.rs").read_bytes(),
                f"benchmark source differs from record for {arm}")
    rows = []
    for arm in ARMS:
        binary_a, binary_b = (build / "bin" / arm for build in (measured, rebuilt))
        text_a, text_b = executable_text(binary_a), executable_text(binary_b)
        hash_a, hash_b = file_hash(binary_a), file_hash(binary_b)
        if declared:
            require(declared[arm] == hash_a, f"retained executable changed for {arm}")
        rows.append((arm, hash_a, hash_b, text_a[0], text_b[0], text_a[1], text_b[1],
                     "yes" if hash_a == hash_b else "no", "yes" if text_a == text_b else "no"))
    return rows


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("timing", type=Path)
    parser.add_argument("measured", type=Path)
    parser.add_argument("rebuilt", type=Path)
    parser.add_argument("--launch-script", type=Path)
    parser.add_argument("--build-receipt", type=Path)
    args = parser.parse_args()
    rows = compare(args.timing, args.measured, args.rebuilt, args.launch_script, args.build_receipt)
    report = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    report.writerow(("arm", "measured_sha256", "rebuilt_sha256", "measured_text_bytes", "rebuilt_text_bytes",
                     "measured_text_sha256", "rebuilt_text_sha256", "same_elf", "same_text"))
    report.writerows(rows)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"verification failed: {error}")
