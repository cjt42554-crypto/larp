"""Independently check each returned dword and the completeness of each matrix."""

import argparse
import csv
from dataclasses import dataclass
import hashlib
from itertools import product
from pathlib import Path
import struct


CASES = (
    "diamond-uniform",
    "diamond-nonuniform",
    "loop-invariant",
    "loop-mixed",
    "tile8",
)
SENTINEL = 0xDEAD4EED


@dataclass(frozen=True)
class Trial:
    case: str
    wave: int
    mask: int
    slot: int

    @property
    def words(self):
        return self.wave * (16 if self.case.startswith("loop-") else 1)

    def value(self, position):
        slot = self.slot
        if self.case.startswith("loop-"):
            group, offset = divmod(position, 4 * self.wave)
            lane, trip = divmod(offset, 4)
            if trip >= group:
                return SENTINEL
            taps = 4 if self.case == "loop-mixed" else 1
            addresses = [(slot, offset + tap) for tap in range(taps)]
            if self.case == "loop-mixed":
                addresses += [(4 + trip, offset), (lane % 4, offset)]
        else:
            parity = position % 2
            if self.case == "diamond-nonuniform":
                slot = position % 4
            if self.case == "region-uniform":
                slot = parity
            taps = 8 if self.case == "tile8" else 1
            addresses = [(slot, position + parity + tap * 2) for tap in range(taps)]
        return sum((slot_id + 1) * (2**20) + (word_idx + 1) * 13
                   for slot_id, word_idx in addresses)


def check_file(path, mode):
    adapter = path.stem
    waves = [32, 64] if adapter == "radeon" else [32]
    cases = {Trial(*args) for args in product(CASES, waves, [127, 255], range(4))}
    cases |= {Trial("region-uniform", 32, mask, 2) for mask in (127, 255)}
    expected_keys = {(trial, word) for trial in cases for word in range(trial.words)}
    totals = {case: [0, 0, 0, 0] for case in CASES + ("region-uniform",)}
    output_words = {}
    with path.open() as source:
        for row in csv.DictReader(source, delimiter="\t"):
            trial = Trial(row["case"], int(row["wave"]), int(row["mask"]), int(row["uniform_slot"]))
            position = int(row["word"])
            expected_keys.remove((trial, position))
            want = trial.value(position)
            assert int(row["expected"], 16) == want, (trial, position)
            got = int(row["actual"], 16)
            output_words[trial, position] = got
            counts = totals[trial.case]
            counts[0] += 1
            counts[1] += want != SENTINEL
            counts[2] += want == SENTINEL
            counts[3] += want != got
    assert not expected_keys, (adapter, len(expected_keys))
    if mode == "summary":
        for case, counts in totals.items():
            print(adapter, case, *counts, sep="\t")
    else:
        for case in (*CASES, "region-uniform"):
            for wave, mask in product(waves, (127, 255)):
                group = sorted(
                    (trial.slot, index, value)
                    for (trial, index), value in output_words.items()
                    if (trial.case, trial.wave, trial.mask) == (case, wave, mask)
                )
                if group:
                    data = b"".join(struct.pack("<I", value) for _, _, value in group)
                    print(adapter, case, wave, mask, len(group), hashlib.sha256(data).hexdigest(),
                          sep="\t")
    return sum(counts[3] for counts in totals.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--digests", action="store_true")
    parser.add_argument("readbacks", nargs="+", type=Path)
    args = parser.parse_args()
    if args.digests:
        print("adapter\tcase\twave\tmask\twords\tsha256_little_endian_u32")
    else:
        print("adapter\tcase\twords\twrites\tsentinels\tmismatches")
    mode = "digests" if args.digests else "summary"
    failures = sum(check_file(path, mode) for path in args.readbacks)
    raise SystemExit(int(failures != 0))
