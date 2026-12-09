"""Verify raw XApu fixture samples and compare GNU/Wine with native MSVC."""

import argparse
import csv
from pathlib import Path
import re
import struct

from run import MODES, ROLES


PCM_CASES = (
    "pcm-24000-0.500",
    "pcm-24000-1.000",
    "pcm-48000-1.000",
    "pcm-48000-1.500",
)
FRAMES = dict(
    {
        "fifo-in": 2501,
        "fifo-head-out": 480,
        "fifo-next-out": 480,
        "opus-decode-in": 960,
        "opus-decode-1-1-out": 960,
        "opus-decode-0.5-2-out": 960,
        "opus-convert-in": 9600,
        "opus-convert-out": 4800,
    },
    **{f"{case}-in": 7501 for case in PCM_CASES},
    **{f"{case}-out": 4800 for case in PCM_CASES},
)
RECORD = re.compile(r"\bTONE_BITS case=([-.\w]+) frames=(\d+) fnv1a64=([a-f0-9]{16})")


def fnv1a64(data):
    value = 0xCBF29CE484222325
    for byte in data:
        value = (value ^ byte) * 0x100000001B3 & 0xFFFFFFFFFFFFFFFF
    return f"{value:016x}"


def read_suite(root, role, mode):
    folder = root / role / mode
    log = (folder / "test.log").read_text(encoding="utf-8")
    assert "test result: ok. 4 passed; 0 failed;" in log, folder
    records = RECORD.findall(log)
    assert len(records) == len(FRAMES) == len({case for case, _, _ in records}), folder
    assert {case for case, _, _ in records} == FRAMES.keys(), folder
    assert {path.stem for path in folder.glob("*.f32le")} == FRAMES.keys(), folder
    samples = {}
    for case, frames, digest in records:
        payload = (folder / f"{case}.f32le").read_bytes()
        assert int(frames) == FRAMES[case] == len(payload) // 4 and len(payload) % 4 == 0, case
        assert fnv1a64(payload) == digest, (folder, case, digest)
        samples[case] = payload
    assert samples["fifo-head-out"] == samples["fifo-in"][:480 * 4], folder
    assert samples["fifo-next-out"] == samples["fifo-in"][480 * 4:960 * 4], folder
    assert samples["opus-decode-1-1-out"] == samples["opus-decode-0.5-2-out"], folder
    return samples


def read_platform(root):
    data = {(role, mode): read_suite(root, role, mode) for role in ROLES for mode in MODES}
    for mode in MODES:
        for role in ROLES[1:]:
            for case in FRAMES:
                assert data[(role, mode)][case] == data[("baseline", mode)][case], (mode, role, case)
    print(f"{root.name}: six runs, 24 tests, {len(FRAMES)} buffers per run verified")
    return data


def compare_words(left, right):
    assert len(left) == len(right)
    different = [
        (index, lhs, rhs)
        for index, ((lhs,), (rhs,)) in enumerate(zip(struct.iter_unpack("<I", left), struct.iter_unpack("<I", right)))
        if lhs != rhs
    ]
    if not different:
        return 0, "", "", ""
    index, lhs, rhs = different[0]
    return len(different), str(index), f"{lhs:08x}", f"{rhs:08x}"


def compare(gnu, msvc, out):
    mismatches = 0
    with out.open("w", encoding="utf-8", newline="") as file:
        table = csv.writer(file, delimiter="\t", lineterminator="\n")
        table.writerow(("fixture", "buffer", "frames", "gnu_fnv1a64", "msvc_fnv1a64", "different_frames", "first_frame", "gnu_bits", "msvc_bits"))
        # The identical role results were checked before comparing platforms.
        for mode in MODES:
            for case in FRAMES:
                lhs, rhs = (data[("baseline", mode)][case] for data in (gnu, msvc))
                delta = compare_words(lhs, rhs)
                if mode == "fixed" and delta[0]:
                    mismatches += 1
                    print(f"Fixed input mismatch in {case} at frame {delta[1]}: {delta[2]} vs {delta[3]}")
                table.writerow((mode, case, FRAMES[case], fnv1a64(lhs), fnv1a64(rhs), *delta))
    assert mismatches == 0, f"{mismatches} fixed-tone buffers differ; see {out}"
    print(f"All {len(FRAMES)} fixed-tone buffers are byte-identical across GNU/Wine and native MSVC")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path, help="standalone results or GNU/Wine result directory")
    parser.add_argument("msvc", type=Path, nargs="?")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    first = read_platform(args.first)
    if args.msvc:
        assert args.out is not None, "cross-platform comparison needs --out"
        compare(first, read_platform(args.msvc), args.out)


if __name__ == "__main__":
    main()
