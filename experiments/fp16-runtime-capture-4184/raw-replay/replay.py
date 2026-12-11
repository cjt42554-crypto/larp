#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Export and replay ordered synthetic FP16 append-counter readbacks."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
import csv
from hashlib import sha256
from pathlib import Path
from struct import Struct

HERE = Path(__file__).resolve().parent
WIDTHS = (32, 64)
SCENARIOS = {
    "fma-rne-mixed": 11,
    "fma-rne-outside": 11,
    "fma-rne-subnormal-bound": 11,
    "fma-rtz-half-scale": 11,
    "fma-rtz-subnormal-bound": 11,
    "fmac-rtz-mixed": 11,
    "packed-rne-partial": 22,
    "packed-rne-split": 22,
    "packed-rtz-split": 22,
}
KEYS = tuple((width, scenario) for width in WIDTHS for scenario in SCENARIOS)
HEADER = Struct("<2I")
RECORD = Struct("<4I")
BUFFER_SIZE = HEADER.size + 4096 * RECORD.size + 64
INDEX_COLUMNS = ("capture_width", "scenario", "bytes", "count", "overflow", "sha256")
RECORD_COLUMNS = ("capture_width", "scenario", "record_index", "site_word",
                  "wave_width", "active_lanes", "predicate_hits")
HISTOGRAM_COLUMNS = ("scenario", "program-index", "opcode-tag", "byte-offset",
                     "width", "active", "hits", "waves")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def table(path, fields):
    with path.open(newline="", encoding="utf-8") as stream:
        data = csv.DictReader(stream, delimiter="\t")
        check(tuple(data.fieldnames or ()) == fields, f"{path.name}: unexpected columns")
        for row in data:
            check(None not in row and None not in row.values(), f"{path.name}: wrong field count")
            yield row


def write_table(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


def published_histograms(directory):
    histograms = defaultdict(Counter)
    for width in WIDTHS:
        path = directory / f"histogram-wave{width}.tsv"
        for row in table(path, HISTOGRAM_COLUMNS):
            scenario = row["scenario"]
            program, tag, offset, wave, active, hits, visits = map(
                int, (row[field] for field in HISTOGRAM_COLUMNS[1:])
            )
            check(scenario in SCENARIOS and program == 4 and 0 <= tag <= 3 and
                  0 <= offset < 1 << 26 and wave == width and 0 <= hits <= active <= wave
                  and active > 0 and visits > 0, f"{path.name}: invalid histogram row")
            record = (program << 28 | tag << 26 | offset, wave, active, hits)
            counts = histograms[width, scenario]
            check(record not in counts, f"{path.name}: duplicate histogram bucket")
            counts[record] = visits
    check(histograms.keys() == set(KEYS), "published histogram coverage differs")
    return histograms


def replay_buffer(key, metadata, records, histogram):
    width, scenario = key
    size, count, overflow, digest = metadata
    check((size, count, overflow) == (BUFFER_SIZE, SCENARIOS[scenario], 0), f"{key}: invalid header or size")
    check(len(records) == count, f"{key}: wrong record count")
    for site, wave, active, hits in records:
        check(site >> 28 == 4 and wave == width and 0 <= hits <= active <= wave and active > 0,
              f"{key}: invalid record")
    used = HEADER.pack(count, overflow) + b"".join(RECORD.pack(*row) for row in records)
    raw = used + bytes(size - len(used))
    check(sha256(raw).hexdigest() == digest, f"{key}: SHA-256 mismatch")
    check(Counter(records) == histogram, f"{key}: published histogram mismatch")
    return raw


def export(raw_directory, histograms):
    metadata_rows, record_rows = [], []
    for key in KEYS:
        width, scenario = key
        raw = (raw_directory / f"diagnostics-{width}-gpu" / f"{scenario}.bin").read_bytes()
        check(len(raw) == BUFFER_SIZE, f"{key}: unexpected original buffer length")
        count, overflow = HEADER.unpack_from(raw)
        end = HEADER.size + count * RECORD.size
        check(count == SCENARIOS[scenario] and overflow == 0 and not any(raw[end:]),
              f"{key}: original header or trailing padding cannot be represented")
        ordered = list(RECORD.iter_unpack(raw[HEADER.size:end]))
        metadata = (len(raw), count, overflow, sha256(raw).hexdigest())
        check(replay_buffer(key, metadata, ordered, histograms[key]) == raw, f"{key}: export was lossy")
        metadata_rows.append((*key, *metadata))
        for index, (site, wave, active, hits) in enumerate(ordered):
            record_rows.append((*key, index, f"0x{site:08x}", wave, active, hits))
    write_table(HERE / "buffers.tsv", INDEX_COLUMNS, metadata_rows)
    write_table(HERE / "records.tsv", RECORD_COLUMNS, record_rows)


def load():
    metadata, records = {}, defaultdict(list)
    for row in table(HERE / "buffers.tsv", INDEX_COLUMNS):
        key = (int(row["capture_width"]), row["scenario"])
        check(key in KEYS and key not in metadata, f"{key}: unexpected or repeated capture")
        metadata[key] = (*map(int, (row["bytes"], row["count"], row["overflow"])), row["sha256"])
    for row in table(HERE / "records.tsv", RECORD_COLUMNS):
        key = (int(row["capture_width"]), row["scenario"])
        check(key in metadata, f"{key}: unlisted capture")
        ordered = records[key]
        check(int(row["record_index"]) == len(ordered), f"{key}: missing or out-of-order row")
        ordered.append((int(row["site_word"], 16), *map(int, (row["wave_width"], row["active_lanes"],
                                                           row["predicate_hits"]))))
    check(metadata.keys() == records.keys() == set(KEYS), "export coverage differs")
    return metadata, records


def self_test(metadata, records, histograms):
    key = (32, "packed-rne-partial")
    original = records[key]
    changed = original.copy()
    site, wave, active, hits = changed[0]
    changed[0] = (site, wave, active, (hits + 1) % (active + 1))
    reordered = original.copy()
    reordered[0], reordered[-1] = reordered[-1], reordered[0]
    check(reordered != original and Counter(reordered) == histograms[key], "order control is ineffective")
    damaged_histogram = histograms[key].copy()
    damaged_histogram[original[0]] += 1
    for name, data, counts, expected in (
        ("changed hit count", changed, histograms[key], "SHA-256 mismatch"),
        ("reordered records", reordered, histograms[key], "SHA-256 mismatch"),
        ("changed sparse bucket", original, damaged_histogram, "published histogram mismatch"),
    ):
        try:
            replay_buffer(key, metadata[key], data, counts)
        except ValueError as error:
            check(str(error).endswith(expected), f"{name}: unexpected rejection")
        else:
            raise ValueError(f"{name} was accepted")
        print(f"Rejected {name}")


def main():
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    verify = commands.add_parser("verify", help="reconstruct buffers in memory and verify")
    verify.add_argument("results", type=Path, help="directory with published histogram-wave*.tsv")
    verify.add_argument("--self-test", action="store_true")
    verify.add_argument("--output", type=Path, help="write verified buffers to a new directory for GPU replay")
    extract = commands.add_parser("export", help="export the original fixture binaries to TSV")
    extract.add_argument("raw_results", type=Path, help="directory with diagnostics-WIDTH-gpu subdirectories")
    extract.add_argument("results", type=Path, help="directory with published histogram-wave*.tsv")
    args = parser.parse_args()
    try:
        histograms = published_histograms(args.results)
        if args.command == "export":
            export(args.raw_results, histograms)
        metadata, records = load()
        buffers = {key: replay_buffer(key, metadata[key], records[key], histograms[key]) for key in KEYS}
        if args.command == "verify" and args.output is not None:
            args.output.mkdir(parents=True, exist_ok=False)
            for width in WIDTHS:
                folder = args.output / f"diagnostics-{width}-gpu"
                folder.mkdir()
                for scenario in SCENARIOS:
                    (folder / f"{scenario}.bin").write_bytes(buffers[width, scenario])
        print(f"Verified {len(KEYS)} buffers of {BUFFER_SIZE:,} bytes, "
              f"{sum(map(len, records.values()))} records, "
              f"{sum(map(len, histograms.values()))} published buckets")
        if args.command == "verify" and args.self_test:
            self_test(metadata, records, histograms)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
