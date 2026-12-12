#!/usr/bin/env python3
"""Collect and audit the paired legacy chain timing fixture using text alone."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from itertools import product
from pathlib import Path
import re
from statistics import median, quantiles
import sys


# The identities and queue timestamp units recorded by this two-device fixture.
CARDS = {"radeon": ("1002:13c0", 64, 100_000_000), "nvidia": ("10de:2d59", 32, 1_000_000_000)}
PROGRAMS = tuple(f"{kind}-{depth}" for kind, depth in product(("mul", "ss", "su", "us", "uu"), (16, 64, 256)))
CASES = tuple(product(PROGRAMS, (0, 1), (4096, 16384)))
THREADS = 64
PAIRS = 64
WARMUP = 12
ROWS = len(CASES) * PAIRS
PAIR_HEADER = "program\troot\tgroups\tpass\tpair\torder\thz\ta_ticks\tb_ticks"
RUN_HEADER = (
    "run", "gpu", "round", "series_index", "execution_index", "left", "right", "raw_a", "raw_b",
    "adapter", "flags", "guest_wave", "available_min", "available_max", "hz", "pairs", "readback_cells",
    "harness_passes", "timing_sha256", "readback_sha256",
)
LABEL = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
ADAPTER = re.compile(r"adapter=([0-9a-f]{4}:[0-9a-f]{4}) flags=(0x[0-9a-f]+) guest_wave=(\d+) available_waves=(\d+)\.\.=(\d+)")
READBACK = re.compile(r"readback program=([a-z0-9-]+) root_set=(\d+) groups=(\d+) words_per_variant=(\d+) hash=([0-9a-f]{16})")
RESULT = re.compile(r"test result: ok\. 1 passed; 0 failed; 0 ignored; 0 measured; \d+ filtered out; finished in \d+(?:\.\d+)?s")
TEST_NAME = "test emit::buffer_tests::gpu::chain::compare_chains ..."


class AuditError(ValueError):
    pass


def require(condition, context):
    if not condition:
        raise AuditError(context)


@dataclass(frozen=True)
class Run:
    gpu: str
    direction: str
    series_index: int
    execution_index: int
    left: str
    right: str

    @property
    def arms(self):
        return (self.left, self.right) if self.direction == "t1" else (self.right, self.left)

    @property
    def name(self):
        return "-".join((self.direction, self.gpu, *self.arms))


@dataclass
class Capture:
    timing: bytes
    readback: bytes
    profile: tuple
    digests: tuple
    pairs: list


def text_lines(data, context):
    require(data.endswith(b"\n"), f"{context}: missing final line ending")
    try:
        return [line.removesuffix("\r") for line in data.decode("ascii").split("\n")[:-1]]
    except UnicodeDecodeError as error:
        raise AuditError(f"{context}: expected ASCII text") from error


def read_series(path):
    pairs = []
    for line in path.read_text(encoding="ascii").splitlines():
        words = line.partition("#")[0].split()
        if words:
            require(len(words) == 2 and all(LABEL.fullmatch(word) for word in words),
                    "series.txt must have exactly two safe arm labels per entry")
            pairs.append(tuple(words))
    require(pairs, "series.txt has no comparisons")
    return pairs


def plan(series):
    indexed = list(enumerate(series, 1))
    runs = [
        Run(gpu, direction, index, execution, *arms)
        for gpu, direction in product(CARDS, ("t1", "t2"))
        for execution, (index, arms) in enumerate(indexed if direction == "t1" else reversed(indexed), 1)
    ]
    require(len({run.name for run in runs}) == len(runs), "series has duplicate or ambiguous run names")
    return runs


def require_names(actual, expected, context):
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)
    require(not missing and not extra, f"{context}: missing={missing}, extra={extra}")


def raw_order(root, slot):
    return "AB" if (WARMUP + root + slot) % 2 == 0 else "BA"


def normalise(run, root, slot, a, b):
    order = raw_order(root, slot)
    return (order, a, b) if run.direction == "t1" else (order[::-1], b, a)


def parse_samples(run, data):
    lines = text_lines(data, run.name)
    require(len(lines) == ROWS + 1 and lines[0] == PAIR_HEADER, f"{run.name}: timing header or row count")
    hz = CARDS[run.gpu][2]
    samples = []
    for case_index, (program, root, groups) in enumerate(CASES):
        for pair in range(PAIRS):
            row = case_index * PAIRS + pair
            fields = lines[row + 1].split("\t")
            expected = (program, str(root), str(groups), str(root), str(pair), raw_order(root, pair), str(hz))
            require(len(fields) == 9 and tuple(fields[:7]) == expected,
                    f"{run.name}: row {row + 2} expected {expected}, saw {tuple(fields[:7])}")
            require(all(v.isdecimal() and 1 <= len(v) <= 20 for v in fields[7:]),
                    f"{run.name}: invalid tick field at row {row + 2}")
            a, b = map(int, fields[7:])
            require(0 < a < hz * 1200 and 0 < b < hz * 1200,
                    f"{run.name}: invalid dispatch duration at row {row + 2}")
            samples.append((a, b))
    return samples


def parse_readback(run, data):
    lines = text_lines(data, f"{run.name} readback")
    require(len(lines) == len(CASES) + 1, f"{run.name}: wrong readback record count")
    match = ADAPTER.fullmatch(lines[0])
    require(match is not None, f"{run.name}: malformed adapter record")
    pci, flags, guest, minimum, maximum = match.groups()
    want_pci, want_guest, _ = CARDS[run.gpu]
    require(pci == want_pci and int(flags, 16) & 2 == 0 and int(guest) == want_guest,
            f"{run.name}: wrong adapter, software flag or guest width")
    require(0 < int(minimum) <= int(guest) <= int(maximum) <= 128,
            f"{run.name}: inconsistent reported wave range")
    digests = []
    for line, (program, root, groups) in zip(lines[1:], CASES):
        match = READBACK.fullmatch(line)
        expected = (program, str(root), str(groups), str(groups * THREADS))
        require(match is not None and match.groups()[:4] == expected,
                f"{run.name}: readback does not cover {expected}")
        digests.append(match[5])
    return (pci, flags, guest, minimum, maximum), tuple(digests)


def load_capture(run, timing, readback):
    profile, digests = parse_readback(run, readback)
    return Capture(timing, readback, profile, digests, parse_samples(run, timing))


def manifest(runs, captures):
    reference = captures[0].digests
    profiles = {}
    lines = ["\t".join(RUN_HEADER)]
    for run, capture in zip(runs, captures, strict=True):
        require(profiles.setdefault(run.gpu, capture.profile) == capture.profile, f"{run.name}: adapter profile drift")
        for case, a, b in zip(CASES, reference, capture.digests, strict=True):
            require(a == b, f"{run.name}: readback digest changed for {case} ({a} versus {b})")
        fields = (
            run.name, run.gpu, run.direction, run.series_index, run.execution_index, run.left, run.right,
            *run.arms, *capture.profile, CARDS[run.gpu][2], len(capture.pairs), len(capture.digests), 1,
            sha256(capture.timing).hexdigest(), sha256(capture.readback).hexdigest(),
        )
        lines.append("\t".join(map(str, fields)))
    return "\n".join(lines) + "\n"


def check_batch(group, log):
    actual = [line.split() for line in text_lines(log, "batch receipt")]
    expected = [[run.name, str(ROWS), "0"] for run in group]
    require(actual == expected, f"{group[0].gpu} {group[0].direction}: batch order, coverage or row count")


def check_device(run, log, readback):
    lines = log.decode("utf-8", errors="replace").splitlines()
    expected = [
        line for line in lines if line.startswith("adapter=") or line.startswith("readback ")
    ]
    require(expected == text_lines(readback, run.name), f"{run.name}: readback receipt disagrees with device log")
    statuses = [line for line in lines if line.startswith("test result:")]
    require(sum(line.startswith(TEST_NAME) for line in lines) == 1
            and len(statuses) == 1 and RESULT.fullmatch(statuses[0]),
            f"{run.name}: missing successful compare_chains result")


def collect(source, destination, capture_dir, series_path):
    series = read_series(series_path or source / "public" / "series.txt")
    runs = plan(series)
    if capture_dir is None:
        hint = Path((source / "folder").read_text(encoding="utf-8").strip())
        capture_dir = source / hint
    expected = {run.name for run in runs}
    actual = {path.name for path in capture_dir.iterdir() if path.name.startswith(("t1-", "t2-"))}
    require_names(actual, expected, "capture directories")
    for gpu, direction in product(CARDS, ("t1", "t2")):
        group = [run for run in runs if (run.gpu, run.direction) == (gpu, direction)]
        check_batch(group, (source / f"{gpu}-{direction}.log").read_bytes())
    captures = []
    for run in runs:
        directory = capture_dir / run.name
        timing = (directory / "pairs.tsv").read_bytes()
        reads = (directory / "reads.txt").read_bytes()
        check_device(run, (directory / "device.log").read_bytes(), reads)
        captures.append(load_capture(run, timing, reads))
    signatures = manifest(runs, captures)

    # Commit the receipt last. A partial output directory fails verification.
    destination.mkdir()
    raw = destination / "runs"
    raw.mkdir()
    for run, capture in zip(runs, captures, strict=True):
        (raw / f"{run.name}.tsv").write_bytes(capture.timing)
        (raw / f"{run.name}.readback.txt").write_bytes(capture.readback)
    (destination / "series.txt").write_bytes("".join(f"{a} {b}\n" for a, b in series).encode("ascii"))
    (destination / "runs.tsv").write_bytes(signatures.encode("ascii"))
    return runs, captures


def load_bundle(bundle):
    for path in (bundle, bundle / "runs", bundle / "series.txt", bundle / "runs.tsv"):
        require(not path.is_symlink(), f"unexpected symlink {path.name}")
    runs = plan(read_series(bundle / "series.txt"))
    raw = bundle / "runs"
    expected = {f"{run.name}{suffix}" for run in runs for suffix in (".tsv", ".readback.txt")}
    found = {path.name for path in raw.iterdir()}
    require_names(found, expected, "bundle runs")
    for name in expected:
        path = raw / name
        require(path.is_file() and not path.is_symlink(), f"expected regular file {name}")
    captures = [
        load_capture(run, (raw / f"{run.name}.tsv").read_bytes(), (raw / f"{run.name}.readback.txt").read_bytes())
        for run in runs
    ]
    require((bundle / "runs.tsv").read_bytes() == manifest(runs, captures).encode("ascii"),
            "runs.tsv differs from validated run metadata or file digests")
    return runs, captures


def delta(a, b):
    return 100.0 * (b - a) / a


def summary(runs, captures, detail):
    buckets = defaultdict(list)
    for run, capture in zip(runs, captures, strict=True):
        for index, case in enumerate(CASES):
            program, root, groups = case
            key = (run.gpu, run.series_index, run.left, run.right, program)
            if detail == "case":
                key += (root, groups)
            for pair, (a, b) in enumerate(capture.pairs[index * PAIRS : (index + 1) * PAIRS]):
                order, left, right = normalise(run, root, pair, a, b)
                buckets[key].append((run.direction, order, delta(left, right)))

    dimensions = ("gpu", "series_index", "left", "right", "program")
    if detail == "case":
        dimensions += ("root", "groups")
    print("\t".join((*dimensions, "pairs", "median_pct", "p25_pct", "p75_pct", "t1_median_pct",
                     "t2_median_pct", "t1_AB_median_pct", "t1_BA_median_pct", "t2_AB_median_pct",
                     "t2_BA_median_pct", "t2_minus_t1_pp", "AB_minus_BA_pp")))
    for key in sorted(buckets):
        values = buckets[key]
        all_ratios = [percent for _, _, percent in values]
        q1, q2, q3 = quantiles(all_ratios, n=4, method="inclusive")
        by_direction = [median(p for d, _, p in values if d == direction) for direction in ("t1", "t2")]
        by_both = [
            median(p for d, o, p in values if (d, o) == (direction, order))
            for direction, order in product(("t1", "t2"), ("AB", "BA"))
        ]
        by_order = [median(p for _, o, p in values if o == order) for order in ("AB", "BA")]
        stats = (q2, q1, q3, *by_direction, *by_both, by_direction[1] - by_direction[0], by_order[0] - by_order[1])
        print("\t".join((*map(str, key), str(len(values)), *(f"{value:.6f}" for value in stats))))


def aligned(runs, captures, pair, gpu):
    selected = {
        (run.gpu, run.direction): (run, capture)
        for run, capture in zip(runs, captures, strict=True)
        if (run.left, run.right) == pair and (gpu is None or run.gpu == gpu)
    }
    require(selected, "alignment requires a pair named in forward series order")
    print("gpu\tleft\tright\tprogram\troot\tgroups\tpass\tpair\thz\tt1_order\tt1_left_ticks\t"
          "t1_right_ticks\tt2_order\tt2_left_ticks\tt2_right_ticks\tt1_pct\tt2_pct")
    for card in CARDS:
        if (card, "t1") not in selected:
            continue
        forward, reverse = (selected[(card, direction)] for direction in ("t1", "t2"))
        for index, (program, root, groups) in enumerate(CASES):
            for sample in range(PAIRS):
                row = index * PAIRS + sample
                one = normalise(forward[0], root, sample, *forward[1].pairs[row])
                two = normalise(reverse[0], root, sample, *reverse[1].pairs[row])
                fields = (card, *pair, program, root, groups, root, sample, CARDS[card][2], *one, *two,
                          f"{delta(*one[1:]):.6f}", f"{delta(*two[1:]):.6f}")
                print("\t".join(map(str, fields)))


def self_test(runs, captures):
    def rejects(label, operation):
        try:
            operation()
        except AuditError as error:
            print(f"rejected {label} — {error}")
        else:
            raise AuditError(f"mutation was accepted: {label}")

    run, capture = runs[0], captures[0]
    lines = capture.timing.splitlines(keepends=True)
    rejects("one omitted timing row", lambda: parse_samples(run, b"".join(lines[:-1])))
    rejects("one duplicated timing row", lambda: parse_samples(run, b"".join(lines[:2] + lines[1:-1])))
    inverted = lines[1].replace(b"\tAB\t", b"\tBA\t")
    rejects("flipped first dispatch order", lambda: parse_samples(run, b"".join([lines[0], inverted, *lines[2:]])))
    exchanged = lines[:1] + lines[1 + PAIRS : 1 + 2 * PAIRS] + lines[1 : 1 + PAIRS] + lines[1 + 2 * PAIRS :]
    rejects("reordered group blocks", lambda: parse_samples(run, b"".join(exchanged)))
    bad_clock = lines[1].replace(f"\t{CARDS[run.gpu][2]}\t".encode(), b"\t1\t")
    rejects("changed queue frequency", lambda: parse_samples(run, b"".join([lines[0], bad_clock, *lines[2:]])))
    names = {entry.name for entry in runs}
    rejects("one omitted run", lambda: require_names(names - {run.name}, names, "mutation"))
    reads = capture.readback.splitlines(keepends=True)
    rejects("one omitted readback", lambda: parse_readback(run, b"".join(reads[:-1])))
    changed = reads[1].replace(capture.digests[0].encode(), b"0123456789abcdef")
    alternate_reads = b"".join([reads[0], changed, *reads[2:]])
    alternate = load_capture(run, capture.timing, alternate_reads)
    rejects("one changed readback digest", lambda: manifest(runs, [alternate, *captures[1:]]))
    group = [entry for entry in runs if (entry.gpu, entry.direction) == (run.gpu, run.direction)]
    if len(group) > 1:
        out_of_order = "".join(f"{entry.name} {ROWS} 0\n" for entry in reversed(group)).encode()
        rejects("reversed batch order", lambda: check_batch(group, out_of_order))
    reversed_run = Run(run.gpu, "t2", run.series_index, run.execution_index, run.left, run.right)
    require(normalise(run, 0, 0, 100, 120) == ("AB", 100, 120)
            and normalise(reversed_run, 0, 0, 120, 100) == ("BA", 100, 120),
            "reverse normalization changed role or order")
    print("validated reverse normalization of both roles and dispatch order")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("collect", help="validate scratch receipts and write a portable bundle")
    capture.add_argument("source", type=Path)
    capture.add_argument("destination", type=Path)
    capture.add_argument("--captures", type=Path, help="capture root instead of the scratch folder pointer")
    capture.add_argument("--series", type=Path, help="series file instead of public/series.txt")
    for command in ("verify", "summary", "aligned", "self-test"):
        sub = commands.add_parser(command)
        sub.add_argument("bundle", type=Path)
    commands.choices["summary"].add_argument("--detail", choices=("program", "case"), default="program")
    commands.choices["aligned"].add_argument("pair", nargs=2)
    commands.choices["aligned"].add_argument("--gpu", choices=tuple(CARDS))
    args = parser.parse_args()
    try:
        if args.command == "collect":
            runs, captures = collect(args.source, args.destination, args.captures, args.series)
        else:
            runs, captures = load_bundle(args.bundle)
        if args.command in ("collect", "verify"):
            print(f"Verified {len(runs)} runs, {len(runs) * ROWS} timing pairs and "
                  f"{len(runs) * len(CASES)} case readbacks across both GPUs.")
        elif args.command == "summary":
            summary(runs, captures, args.detail)
        elif args.command == "aligned":
            aligned(runs, captures, tuple(args.pair), args.gpu)
        else:
            self_test(runs, captures)
    except (AuditError, OSError, UnicodeError) as error:
        parser.exit(1, f"Audit failed: {error}\n")


if __name__ == "__main__":
    main()
