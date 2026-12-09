"""Summarize paired captures, unique DXIL sizes, move counts, and validation."""

from collections import Counter
import csv
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name):
    with (HERE / name).open() as stream:
        return tuple(csv.DictReader(stream, delimiter="\t"))


def print_mask(rows, validators, mask):
    keys = [f"{key}_{mask}" for key in ("sha256", "bytes", "handles_moved", "finish_attempts")]
    sizes = {}
    total = applied = moves = attempts = 0
    for row in rows:
        digest, raw_size, raw_moves, raw_attempts = [row[k] for k in keys]
        size, moved = int(raw_size), int(raw_moves)
        assert sizes.setdefault(digest, size) == size == int(validators[digest]["bytes"])
        total += size
        applied += moved > 0
        moves += moved
        attempts += int(raw_attempts)
    validated = Counter(validators[digest]["valid"] for digest in sizes)
    print(f"mask={mask} finals={len(rows)} attempts={attempts} unique={len(sizes)} "
          f"bytes_repeated={total} bytes_unique={sum(sizes.values())} outputs_with_moves={applied} "
          f"moved_handles={moves} valid={validated['1']} invalid={validated['0']}")


pairs = load("pairs.tsv")
validator_rows = load("validation.tsv")
validators = {row["sha256"]: row for row in validator_rows}
print(f"test_methods={len({row['test'] for row in pairs})}")
print_mask(pairs, validators, 127)
print_mask(pairs, validators, 255)
changed = [row for row in pairs if row["sha256_127"] != row["sha256_255"]]
print(f"changed_finals={len(changed)} validation_union={len(validators)}")
for row in changed:
    print(row["test"], row["output"], row["bytes_127"], row["bytes_255"], row["handles_moved_255"], sep="\t")
