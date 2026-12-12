"""Recompute fixed-window and full-rotation DSP pair results and verify their receipts."""

import argparse
import csv
from decimal import Decimal
from fractions import Fraction
import json
from pathlib import Path
import re
import shutil
from statistics import median

HERE = Path(__file__).resolve().parent
BASE_CPUS = (18, 29)
EXTRA_CPUS = (1, 11)
ROUNDS = 10
GRIDS = {
    "windows": ((896, 1, 75), (1023, 1, 75), (1024, 1, 75), (1025, 1, 75),
                (1152, 1, 75), (1024, 4, 75)),
    "rotation": ((1024, 1, 1024), (1024, 4, 1024)),
}
CONTRASTS = {
    "grouping": ("paired-split", "single-split"),
    "traversal": ("single-split", "single-wrapped"),
}
ARMS = ("main", "pr4649")
FILES = ("comparison.json", "timing.tsv", "timing-summary.tsv", "numerics.tsv", "unit-tests.txt")
PARITY = ("test modules::dsp::convolution::density_probe::dense_accumulation_is_bit_exact"
          " ... dense parity: 103 ring layouts, 210944 bit-exact components")
PARITY_PASS = re.compile(r"test result: ok\. 1 passed; 0 failed; 0 ignored; 0 measured; "
                        r"15 filtered out; finished in [0-9.]+s")
UNIT_PASS = re.compile(r"(main|pr4649): test result: ok\. 15 passed; 0 failed; 1 ignored; "
                      r"0 measured; 0 filtered out; finished in [0-9.]+s")
PRINTED = re.compile(r"\s*(\d+) partitions,\s+(\d+) active: main ([0-9.]+) us, PR ([0-9.]+) us, ([0-9.]+)x paired")
SLOTS = tuple((window, contrast) for window in GRIDS for contrast in CONTRASTS)
STREAM = ((1, 1), (2, 4), (13, 1), (64, 1), (257, 4), (5, 0))
PERIODIC = ((1, 1), (8, 1), (32, 1), (64, 1), (257, 1), (257, 4),
            (1024, 1), (1024, 4), (6000, 1), (6000, 4))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_table(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def write_table(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


def active_parts(parts, stride):
    return 0 if stride == 0 else parts if stride == 1 else parts - (parts + 3) // 4


def rounded(exact):
    return f"{float(exact):.5f}"


def matches_rounded(text, expected, digits, role):
    observed = Decimal(text)
    require(observed.is_finite()
            and abs(Fraction(observed) - expected) <= Fraction(1, 2 * 10**digits), role)


def terminal_records(path):
    groups = {}
    evidence = []
    current = []
    markers = {f"verified {window} {contrast}": (window, contrast) for window, contrast in SLOTS}
    for line in path.read_text(encoding="utf-8").splitlines():
        if (line in (PARITY, "avx2_and_fma=true", "Checking main", "Checking pr4649")
                or PARITY_PASS.fullmatch(line) or UNIT_PASS.fullmatch(line) or PRINTED.fullmatch(line)):
            current.append(line)
            evidence.append(line)
        if line in markers:
            require(markers[line] not in groups, f"duplicate terminal run in {path.name}")
            evidence.append(line)
            groups[markers[line]] = current
            current = []
    return groups, evidence


def verify_terminal(lines, unit_rows, cases, label):
    # The collector prints the two dedicated parity tests before executing the two full suites.
    require(lines[:6:2] == [PARITY, PARITY, "Checking main"], f"missing parity witness for {label}")
    require(PARITY_PASS.fullmatch(lines[1]) and PARITY_PASS.fullmatch(lines[3]),
            f"missing standalone test success for {label}")
    require(lines[5:10] == [unit_rows[0], "avx2_and_fma=true", "Checking pr4649", unit_rows[1],
                             "avx2_and_fma=true"], f"unit or CPU gate receipt differs for {label}")
    require(len(lines[10:]) == len(cases), f"terminal timing length differs for {label}")
    result = []
    for line, (parts, stride, _) in zip(lines[10:], cases):
        printed = PRINTED.fullmatch(line)
        require(printed is not None, f"malformed terminal timing for {label}")
        n, active, before, after, ratio = printed.groups()
        require((int(n), int(active)) == (parts, active_parts(parts, stride)), label)
        result.append((before, after, ratio))
    return result


def numeric_rows(path, label):
    numeric = read_table(path / "numerics.tsv")
    units = (path / "unit-tests.txt").read_text().splitlines()
    expect = {("stream", n, stride): (n + 14) * 1024 for n, stride in STREAM}
    expect.update({("periodic", n, stride): 16 * 1024 for n, stride in PERIODIC})
    require(len(numeric) == 32 and len(units) == 2, f"bad numerical coverage in {label}")
    clean = {}
    for arm, line in zip(ARMS, units):
        counted = UNIT_PASS.fullmatch(line)
        require(counted is not None and counted[1] == arm, f"unit test receipt differs in {label}")
        rows = {}
        for row in numeric:
            if row["variant"] != arm:
                continue
            n, stride = int(row["partitions"]), int(row["stride"])
            key = (row["mode"], n, stride)
            require(key in expect and key not in rows, f"unexpected numeric case {key} in {label}")
            active = active_parts(n, stride)
            require(int(row["active"]) == active and int(row["samples"]) == expect[key],
                    f"bad sample coverage at {key}")
            peak, rms = Decimal(row["relative_peak"]), Decimal(row["relative_rms"])
            require(peak.is_finite() and rms.is_finite() and 0 <= peak < Decimal("5e-5")
                    and 0 <= rms < Decimal("2e-5"), f"numeric thresholds exceeded at {key}")
            require(active or peak == rms == 0, f"silent case differs in {label}")
            rows[key] = (peak, rms)
        require(rows.keys() == expect.keys(), f"missing numeric case in {label}")
        clean[arm] = rows
    require(clean["main"] == clean["pr4649"], f"numeric metrics differ in {label}")
    return units, clean["main"], sum(expect.values())


def verify_identity(receipt, anchors, platform, cpu, topology, contrast, label):
    control, candidate = CONTRASTS[contrast]
    require(receipt["aliases"] == dict(zip(ARMS, (control, candidate))), f"wrong arm map in {label}")
    require(receipt["rounds"] == ROUNDS, f"wrong round count in {label}")
    require(receipt["source_projects"] == [anchors["source_projects"][arm] for arm in (control, candidate)],
            f"source-project hash receipt differs in {label}")
    require(receipt["collector_sha256"] == anchors["source_projects"][control]["harness_sha256"]["run.py"],
            f"frozen collector differs in {label}")
    binaries = anchors["binary_sha256"][platform]
    expected = {alias + suffix: binaries[arm][kind]
                for alias, arm in zip(ARMS, (control, candidate))
                for suffix, kind in (("", "bin"), ("-tests", "tests"))}
    require(receipt["binary_sha256"] == expected, f"binary hash receipt differs in {label}")
    host = receipt["host"]
    require(host["os"] == "Linux" and host["affinity"] == [cpu] and host["arch"] == "x86_64"
            and host["thread_siblings"] == topology["smt_siblings"], f"affinity or OS differs in {label}")
    sibling, = (n for n in host["thread_siblings"].split(",") if n != str(cpu))
    busy = receipt["bench_cpu_busy_percent"][f"cpu{sibling}"]
    return (host["cpu"], host["kernel"], host["arch"]), busy


def timings(path, cases, terminal, coordinates):
    raw, stored = read_table(path / "timing.tsv"), read_table(path / "timing-summary.tsv")
    require(len(raw) == 2 * len(cases) * ROUNDS and len(stored) == len(cases),
            f"timing row count differs in {coordinates}")
    sample_rows = iter(raw)
    for index, (parts, stride, blocks) in enumerate(cases):
        active = active_parts(parts, stride)
        ratios, first_control, first_candidate = [], [], []
        all_pairs, elapsed = [], [[], []]
        for round_number in range(1, ROUNDS + 1):
            order = ARMS if (round_number + index) % 2 else ARMS[::-1]
            ns = {}
            for position, alias in enumerate(order, start=1):
                row = next(sample_rows)
                fields = ("partitions", "stride", "active", "round", "position", "blocks")
                expected = (parts, stride, active, round_number, position, blocks)
                require(tuple(int(row[field]) for field in fields) == expected and row["variant"] == alias,
                        f"pair membership, workload, or launch order differs at {coordinates} {expected}")
                ns[alias] = int(row["elapsed_ns"])
                require(ns[alias] > 0, f"nonpositive interval in {coordinates}")
            before, after = (ns[alias] for alias in ARMS)
            ratio = Fraction(before, after)
            ratios.append(ratio)
            (first_control if order[0] == ARMS[0] else first_candidate).append(ratio)
            elapsed[0].append(Fraction(before, blocks * 1000))
            elapsed[1].append(Fraction(after, blocks * 1000))
            all_pairs.append((*coordinates, parts, stride, active, blocks, round_number,
                              order[0], before, after, rounded(ratio)))

        center = median(ratios)
        before, after = map(median, elapsed)
        reduction = 100 * (1 - 1 / center)
        row = stored[index]
        require(tuple(int(row[k]) for k in ("partitions", "stride", "active", "rounds"))
                == (parts, stride, active, ROUNDS), f"summary workload differs at {coordinates}")
        for field, number in {
            "main_median_us": before, "pr_median_us": after, "paired_median_speedup": center,
            "min_pair_speedup": min(ratios), "max_pair_speedup": max(ratios),
        }.items():
            matches_rounded(row[field], number, 5, f"{field} differs at {coordinates} {parts}/{stride}")
        matches_rounded(row["paired_time_reduction_pct"], reduction, 2, f"reduction differs at {coordinates}")
        for text, number in zip(terminal[index], (before, after, center)):
            matches_rounded(text, number, 3, f"printed timing differs at {coordinates} {parts}/{stride}")
        leave_one_out = [median(ratios[:i] + ratios[i + 1:]) for i in range(ROUNDS)]
        faster, slower = sum(x > 1 for x in ratios), sum(x < 1 for x in ratios)
        row = (*coordinates, parts, stride, active, blocks, ROUNDS,
               rounded(before), rounded(after), rounded(center), rounded(min(ratios)), rounded(max(ratios)),
               rounded(reduction), faster, slower, ROUNDS - faster - slower,
               rounded(median(first_control)), rounded(median(first_candidate)),
               rounded(min(leave_one_out)), rounded(max(leave_one_out)))
        yield row, all_pairs


def audit(args):
    anchor = load_json(args.builds)
    topo = {int(row["logical_cpu"]): row for row in read_table(args.topology)}
    require(topo.keys() == set(BASE_CPUS + EXTRA_CPUS), "topology receipt is incomplete")
    require(len({(row["socket"], row["core"]) for row in topo.values()}) == 4, "cores are not distinct")
    rows, pairs, witnesses, availability, checked = [], [], [], [], []
    reference, host = None, None
    cpus = args.cpus or BASE_CPUS + EXTRA_CPUS
    for cpu in cpus:
        for platform in ("linux", "wine"):
            role = f"{platform}-{cpu}"
            root = args.runs / role
            log = args.logs / f"{role}.log" if args.logs else root / "terminal-witness.txt"
            complete_data = all((root / f"{window}-{contrast}" / name).is_file()
                                for window, contrast in SLOTS for name in FILES)
            records, log_lines = terminal_records(log) if log.is_file() else ({}, [])
            complete = complete_data and tuple(records) == SLOTS
            situation = "verified" if complete else "incomplete" if root.exists() or log.exists() else "absent"
            availability.append((platform, cpu, situation))
            if not complete:
                require(args.cpus is None and cpu not in BASE_CPUS, f"missing required records for {role}")
                continue

            for window, contrast in SLOTS:
                path = root / f"{window}-{contrast}"
                identifier = f"{role}/{path.name}"
                identity, busy = verify_identity(
                    load_json(path / "comparison.json"), anchor, platform, cpu, topo[cpu], contrast, identifier,
                )
                host = identity if host is None else host
                require(identity == host, f"host fingerprint differs in {identifier}")
                units, numeric, samples = numeric_rows(path, identifier)
                reference = numeric if reference is None else reference
                require(numeric == reference, f"oracle metrics vary across runs in {identifier}")
                terminal = verify_terminal(records[(window, contrast)], units, GRIDS[window], identifier)
                info = (platform, cpu, topo[cpu]["core"], topo[cpu]["l3_id"], window, contrast)
                for summary, observations in timings(path, GRIDS[window], terminal, info):
                    rows.append(summary)
                    pairs.extend(observations)
                peak = max(value[0] for value in numeric.values())
                rms = max(value[1] for value in numeric.values())
                for arm in CONTRASTS[contrast]:
                    witnesses.append((*info, arm, 103, 210944, 15, 1, len(numeric), samples, peak, rms, busy))
            checked.append((role, root, log_lines))

    args.out.mkdir(parents=True, exist_ok=True)
    info = ("platform", "logical_cpu", "physical_core", "l3_id", "window", "contrast")
    input_shape = ("partitions", "stride", "active", "blocks")
    summary_fields = (*info, *input_shape, "pairs", "control_median_us", "candidate_median_us",
                      "paired_median_ratio", "min_ratio", "max_ratio", "paired_time_reduction_pct",
                      "candidate_faster_pairs", "candidate_slower_pairs", "tied_pairs",
                      "median_control_first", "median_candidate_first", "leave_one_out_min", "leave_one_out_max")
    write_table(args.out / "summary.tsv", summary_fields, rows)
    write_table(args.out / "dense1024.tsv", summary_fields,
                (row for row in rows if row[6:8] == (1024, 1)))
    write_table(args.out / "pairs.tsv", (*info, *input_shape, "round", "first_alias", "control_ns",
                                      "candidate_ns", "ratio"), pairs)
    write_table(args.out / "witnesses.tsv", (*info, "arm", "ring_layouts", "bit_exact_components",
                "unit_tests_passed", "unit_tests_ignored", "oracle_cases", "oracle_samples",
                "max_relative_peak", "max_relative_rms", "sibling_busy_pct"), witnesses)
    write_table(args.out / "availability.tsv", ("platform", "logical_cpu", "status"), availability)
    if args.snapshot:
        require(args.snapshot.resolve() != args.runs.resolve(), "choose a different snapshot directory")
        for role, root, log_lines in checked:
            snapshot = args.snapshot / role
            for window, contrast in SLOTS:
                pair = f"{window}-{contrast}"
                destination = snapshot / pair
                destination.mkdir(parents=True, exist_ok=True)
                for filename in FILES:
                    shutil.copyfile(root / pair / filename, destination / filename)
            (snapshot / "terminal-witness.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    print(f"Verified {len(checked)} platform/CPU runs, {len(rows)} cells, {len(pairs)} timing pairs"
          f" ({2 * len(pairs)} timed processes), and {len(witnesses)} standalone parity witnesses.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, default=HERE / "evidence/runs")
    parser.add_argument("--logs", type=Path, help="original run logs for live receipts")
    parser.add_argument("--builds", type=Path, default=HERE / "evidence/builds.json")
    parser.add_argument("--topology", type=Path, default=HERE / "evidence/topology.tsv")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, help="copy verified receipt files and compact terminal witnesses")
    parser.add_argument("--cpus", type=int, choices=BASE_CPUS + EXTRA_CPUS, nargs="+",
                        help="require and include both targets for exactly these CPUs")
    args = parser.parse_args()
    if args.cpus and len(args.cpus) != len(set(args.cpus)):
        parser.error("each requested CPU can appear once")
    try:
        audit(args)
    except (ValueError, KeyError, OSError, IndexError) as error:
        parser.exit(1, f"audit failed: {error}\n")


if __name__ == "__main__":
    main()
