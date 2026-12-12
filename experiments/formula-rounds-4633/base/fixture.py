#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Construct synthetic formula streams with checked dependency and binary16 output oracles."""

from argparse import ArgumentParser
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
import json
from pathlib import Path
import struct


GROUP_SIZE = 1024
WIDTH = 64
STREAMS = GROUP_SIZE // WIDTH
GROUP_WORDS = 4 * GROUP_SIZE
WORK_BASE = 16
OUTPUT_BASE = 8
SEED_CONTROLS = 2
SEED_CONSTANTS = 4
TABLE_BASE = 8
MAGIC = 0x46334601
U32 = struct.Struct("<I")

COPY, ADD, SUB, MUL, ABS, NEG, MIN, MAX = 2, 3, 4, 5, 7, 8, 9, 10
ARITY = {COPY: 2, ADD: 2, SUB: 2, MUL: 2, ABS: 1, NEG: 1, MIN: 2, MAX: 2}


@dataclass(frozen=True)
class Operation:
    opcode: int
    destination: int
    operands: tuple[tuple[int, ...], ...]


def dyadic(magnitude, exponent):
    return Fraction(magnitude) * Fraction(2) ** exponent


@lru_cache(maxsize=None)
def to_fraction(word):
    exponent, mantissa = (word >> 10) & 31, word & 1023
    assert exponent < 31
    value = dyadic(mantissa, -24) if exponent == 0 else dyadic(1024 | mantissa, exponent - 25)
    return -value if word & 0x8000 else value


def to_half(value, rounding="nearest"):
    sign = 0x8000 if value < 0 else 0
    magnitude = abs(value)
    if not magnitude:
        return sign
    exponent = magnitude.numerator.bit_length() - magnitude.denominator.bit_length()
    if magnitude < dyadic(1, exponent):
        exponent -= 1
    integer = round if rounding == "nearest" else int
    if exponent < -14:
        return sign | integer(magnitude / dyadic(1, -24))
    mantissa = integer(magnitude / dyadic(1, exponent - 10))
    if mantissa == 2048:
        exponent, mantissa = exponent + 1, 1024
    assert exponent <= 15
    return sign | ((exponent + 15) << 10) | (mantissa - 1024)


@lru_cache(maxsize=None)
def calculate(rounding, opcode, x, y=0):
    if opcode == ABS:
        return x & 0x7FFF
    if opcode == NEG:
        return x ^ 0x8000
    left, right = to_fraction(x), to_fraction(y)
    if opcode == MIN or opcode == MAX:
        if left == right:
            assert x == y
        return x if (left <= right if opcode == MIN else left >= right) else y
    if opcode == ADD:
        return 0x8000 if x == y == 0x8000 else to_half(left + right, rounding)
    if opcode == SUB:
        return calculate(rounding, ADD, x, y ^ 0x8000)
    assert opcode == MUL
    return ((x ^ y) & 0x8000) if not left * right else to_half(left * right, rounding)


def encode_program(streams):
    data = [0] * (TABLE_BASE + 8 + len(streams))
    for stream, rounds in enumerate(streams):
        start = len(data) - TABLE_BASE
        data[TABLE_BASE + 8 + stream] = start
        data.append(len(rounds))
        for ops in rounds:
            data.append(len(ops))
            for op in ops:
                while (len(data) - TABLE_BASE) % 8:
                    data.append(0)
                count = len(op.operands)
                operands = [value for lane in op.operands for value in lane]
                assert 1 <= count <= WIDTH
                assert len(operands) == ARITY[op.opcode] * count
                assert all(0 <= v <= 65535 for v in (op.destination, *operands))
                data.extend((op.opcode | ((op.destination & 255) << 8),
                             (op.destination >> 8) | ((count & 255) << 8), count >> 8))
                for operand in operands:
                    data[-1] |= (operand & 255) << 8
                    data.append(operand >> 8)
    return data


def decode_program(data, stream_count):
    for stream in range(stream_count):
        pc = data[TABLE_BASE + 8 + stream]
        count = data[TABLE_BASE + pc]
        pc += 1
        rounds = []
        for _ in range(count):
            slots = data[TABLE_BASE + pc]
            pc += 1
            ops = []
            for _ in range(slots):
                pc = (pc + 7) & ~7
                absolute = TABLE_BASE + pc
                a, b, c = data[absolute:absolute + 3]
                opcode = a & 255
                destination = (a >> 8) | ((b & 255) << 8)
                count = (b >> 8) | ((c & 255) << 8)
                arity = ARITY[opcode]
                ops.append(Operation(opcode, destination, tuple(
                    tuple((data[k] >> 8) | ((data[k + 1] & 255) << 8)
                          for k in range(index, index + arity))
                    for index in range(absolute + 2, absolute + 2 + arity * count, arity)
                )))
                pc = (pc | 3) + arity * count
            rounds.append(tuple(ops))
        yield tuple(rounds)


@dataclass(frozen=True)
class Case:
    name: str
    kind: str
    groups: int
    controls: int = 2048
    constants: int = 2048
    group_offset: int = 0
    heap_cb: bool = False


CASES = (
    Case("rounding-g1", "calibration", 1),
    Case("short-g1", "timed", 1),
    Case("short-g8", "timed", 8),
    Case("long-g1", "timed", 1),
    Case("long-g8", "timed", 8),
    Case("partial-g1", "values", 1, 5, 7),
    Case("edge-g1", "values", 1, 2045, 2065),
    Case("split-g1", "values", 1, 2045, 2065, group_offset=1, heap_cb=True),
    Case("zero-width-g1", "values", 1, 3, 5),
    Case("zero-round-g1", "values", 1, 3, 5),
    Case("slot-snapshot-g1", "diagnostic", 1),
    Case("slot-chain-g1", "diagnostic", 1),
)
BY_NAME = {case.name: case for case in CASES}


def lane_index(group, stream, lane, bank):
    return group * GROUP_WORDS + (stream * WIDTH + lane) * 4 + bank


def initial(group, stream, bank):
    index = lane_index(group, stream, 0, bank)
    if bank == 0:
        return Operation(ADD, index, tuple((lane_index(0, stream, lane, 1), lane_index(0, stream, lane, 3))
                                           for lane in range(WIDTH)))
    return Operation(NEG, index, tuple((lane_index(0, stream, lane, 1),) for lane in range(WIDTH)))


def output(group, stream, bank):
    return Operation(COPY, 0, tuple((group * GROUP_SIZE + stream * WIDTH + lane,
                                     lane_index(group, stream, lane, bank)) for lane in range(WIDTH)))


def exchange(group, stream, read_bank, write_bank, count):
    other = (stream + 5) % STREAMS
    return Operation(ADD, lane_index(group, stream, 0, write_bank),
                     tuple((lane_index(group, other, (lane + 19) % WIDTH, read_bank),
                            lane_index(0, stream, lane, 3)) for lane in range(count)))


def local(group, stream, bank, count, opcode):
    index = lane_index(group, stream, 0, bank)
    return Operation(opcode, index, tuple(
        (index + 4 * lane, lane_index(0, stream, lane, 3)) if ARITY[opcode] == 2 else (index + 4 * lane,)
        for lane in range(count)
    ))


def timed_stream(case, group, stream):
    if case.name.startswith("short"):
        return ((initial(group, stream, 0),),
                (exchange(group, stream, 0, 2, WIDTH),),
                (output(group, stream, 2),))
    rounds = [(initial(group, stream, 0), initial(group, stream, 2))]
    last = 1 + stream % 3
    for round_no in range(1, last + 1):
        if round_no == 1 and last > 1 and stream % 4 == 0:
            rounds.append(())
            continue
        bank = 2 * (round_no % 2)
        count = WIDTH - (stream + round_no) % 9
        ops = [exchange(group, stream, 2 - bank, bank, count)]
        for i in range(3 + stream % 4):
            ops.append(local(group, stream, bank, count, (MUL, SUB, NEG, ADD, ABS, MUL)[i]))
        if round_no == last:
            ops.append(output(group, stream, bank))
        rounds.append(tuple(ops))
    return tuple(rounds)


def edge_stream(case, group, stream):
    if stream != 0:
        return ()
    if case.name == "partial-g1":
        sources = (0, 7, 8, 15, 16, 1023, 4094, 4096)
        destination = 4087
    else:
        sources = (0, 2047, 2048, 4095, 4096, 4115, 4116, 4140)
        destination = 4160
    count = len(sources)
    copy = tuple((group * GROUP_SIZE + lane, destination + 4 * (count - 1 - lane))
                 for lane in range(count))
    return ((Operation(NEG, destination, tuple((index,) for index in sources)),),
            (Operation(COPY, 0, copy),))


def diagnostic_stream(case, stream):
    if case.name == "slot-snapshot-g1" and stream in (0, 8):
        partner = 8 - stream
        swap = Operation(NEG, lane_index(0, stream, 0, 0), tuple(
            (lane_index(0, partner, (lane + 32) % WIDTH, 0),) for lane in range(WIDTH)
        ))
        return ((swap,), (output(0, stream, 0),))
    if case.name == "slot-chain-g1" and stream == 0:
        return ((initial(0, 0, 0),),)
    if case.name == "slot-chain-g1" and stream == 8:
        copy = Operation(COPY, 0, tuple((8 * WIDTH + lane, lane_index(0, 0, (lane + 32) % WIDTH, 0))
                                        for lane in range(WIDTH)))
        return ((initial(0, 8, 2), copy),)
    return ()


def stream_code(case, group, stream):
    if group < case.group_offset or case.name.startswith("zero-"):
        return ()
    if case.kind == "timed":
        return timed_stream(case, group, stream)
    if case.kind == "calibration":
        return ((initial(group, stream, 0),), (output(group, stream, 0),))
    if case.kind == "diagnostic":
        return diagnostic_stream(case, stream)
    return edge_stream(case, group, stream)


@dataclass(frozen=True)
class Access:
    thread: int
    slot: int
    opcode: int
    destination: int
    sources: tuple[int, ...]


def group_rounds(streams, group, count):
    for round_no in range(count):
        accesses = []
        for stream in range(STREAMS):
            rounds = streams[group * STREAMS + stream]
            if round_no >= len(rounds):
                continue
            for slot, op in enumerate(rounds[round_no]):
                for lane, operands in enumerate(op.operands):
                    thread = group * GROUP_SIZE + stream * WIDTH + lane
                    if op.opcode == COPY:
                        out, work = operands
                        accesses.append(Access(thread, slot, COPY, out, (work,)))
                    else:
                        accesses.append(Access(thread, slot, op.opcode, op.destination + lane * 4, operands))
        yield accesses


def dependence_stats(rounds):
    stats = dict(same_slot=0, earlier_slot=0, later_slot=0, cross_lane_writes=0,
                 cross_round=0, operation_slots=0)
    prior = {}
    for actions in rounds:
        writes = defaultdict(list)
        for action in actions:
            if action.opcode != COPY:
                writes[action.destination].append(action)
        stats["operation_slots"] += 1 + max((action.slot for action in actions), default=-1)
        for index, writers in writes.items():
            stats["cross_lane_writes"] += len({action.thread for action in writers}) - 1
            assert len({action.slot for action in writers}) == len(writers), index
        for reader in actions:
            for source in reader.sources:
                if source in prior and prior[source] != reader.thread:
                    stats["cross_round"] += 1
                for writer in writes.get(source, ()):
                    if writer.thread != reader.thread:
                        relation = ("earlier_slot" if writer.slot < reader.slot else
                                    "later_slot" if writer.slot > reader.slot else "same_slot")
                        stats[relation] += 1
        for index, writers in writes.items():
            prior[index] = max(writers, key=lambda writer: writer.slot).thread
    return stats


def half_inputs(length):
    result = []
    for lane in range(length // 4):
        result.extend(tuple(to_half(Fraction(value, 256)) for value in (
            3 + lane % 311, (lane * 17 % 601) - 299, 5 + lane % 253, 144 + (lane * 13 % 128),
        )))
    return result


def calculate_outputs(case, streams, round_count, seed, workspace, outputs, rounding):
    expected_work, expected_out = workspace.copy(), outputs.copy()
    initial_groups = len(seed) // 4
    assert case.groups == 1 or initial_groups <= GROUP_SIZE, "overlapping packed writes"
    start_seed = min(case.group_offset * GROUP_WORDS, len(seed))
    expected_work[WORK_BASE + start_seed:WORK_BASE + len(seed)] = seed[start_seed:]
    work_readers, work_writers, output_writers = defaultdict(set), defaultdict(set), set()
    metrics = defaultdict(int)
    for group in range(case.group_offset, case.group_offset + case.groups):
        group_accesses = tuple(group_rounds(streams, group, round_count))
        for field, value in dependence_stats(group_accesses).items():
            metrics[field] += value
        cached = dict(enumerate(seed[:GROUP_WORDS]))

        def read(index):
            assert 0 <= index < len(workspace) - WORK_BASE - 16
            if (value := cached.get(index)) is not None:
                metrics["cache_reads"] += 1
                return value
            work_readers[index].add(group)
            metrics["backing_reads"] += 1
            return expected_work[WORK_BASE + index]

        def evaluate(action):
            x, *y = map(read, action.sources)
            return x if action.opcode == COPY else calculate(rounding, action.opcode, x, *y)

        def publish(action, value):
            index = action.destination
            if action.opcode == COPY:
                assert 0 <= index < len(outputs) - OUTPUT_BASE - 8
                assert index not in output_writers
                output_writers.add(index)
                expected_out[OUTPUT_BASE + index] = value
            else:
                assert 0 <= index < len(workspace) - WORK_BASE - 16
                work_writers[index].add(group)
                expected_work[WORK_BASE + index] = value
                if index < GROUP_WORDS:
                    cached[index] = value

        for actions in group_accesses:
            if case.kind == "diagnostic":
                for slot in range(1 + max((action.slot for action in actions), default=-1)):
                    pending = [(action, evaluate(action)) for action in actions if action.slot == slot]
                    for action, value in pending:
                        publish(action, value)
            else:
                # The dependency check allows each lane to run its own operations in order.
                for action in sorted(actions, key=lambda action: (action.thread, action.slot)):
                    publish(action, evaluate(action))

    assert all(len(groups | work_readers[index]) == 1 for index, groups in work_writers.items())
    for index in range(start_seed, len(seed)):
        # Packed initialization belongs to the first dispatched group of these fixtures.
        assert not (work_readers[index] - {case.group_offset})
        assert not (work_writers[index] - {case.group_offset})
    assert metrics["cross_lane_writes"] == 0
    assert bool(metrics["same_slot"]) == (case.name == "slot-snapshot-g1")
    assert bool(metrics["earlier_slot"]) == (case.name == "slot-chain-g1")
    assert metrics["later_slot"] == 0
    if case.kind == "timed":
        assert metrics["cross_round"] >= case.groups * GROUP_SIZE
        assert len(output_writers) == case.groups * GROUP_SIZE
    metrics["output_writes"] = len(output_writers)
    return expected_work, expected_out, dict(metrics)


def build_case(case, rounding):
    stream_count = (case.group_offset + case.groups) * STREAMS
    streams = [stream_code(case, group, stream) for group in range(case.group_offset + case.groups)
               for stream in range(STREAMS)]
    program = encode_program(streams)
    assert list(decode_program(program, stream_count)) == streams

    control_words = ((case.controls + 3) // 4) * 4
    constant_words = ((case.constants + 3) // 4) * 4
    seed = half_inputs(control_words + constant_words)
    if case.kind == "calibration":
        seed[1], seed[3], seed[5], seed[7] = 0x3C00, 0x1600, 0xBC00, 0x9600
    controls = [0x7777] * (SEED_CONTROLS * 4) + seed[:control_words]
    constants = [0x6666] * (SEED_CONSTANTS * 4) + seed[control_words:]
    work_words = max((case.group_offset + case.groups) * GROUP_WORDS, len(seed)) + 96
    workspace = [0x3555] * (WORK_BASE + work_words + 16)
    workspace[WORK_BASE:WORK_BASE + work_words] = [0x3000 + (i * 17) % 251 for i in range(work_words)]
    output_words = [0xFFFF] * (OUTPUT_BASE + (case.group_offset + case.groups) * GROUP_SIZE + 8)
    count = max(map(len, streams))
    width = 0 if case.name == "zero-width-g1" else WIDTH
    rounds = 1 if case.name == "zero-width-g1" else count
    expected_work, expected_out, metrics = calculate_outputs(case, streams, count, seed, workspace,
                                                               output_words, rounding)
    user = [0, 0, 0, 0, 3 << 5, case.group_offset, 0, 0]
    tables = [0] * 3 + list(range(1, 9))
    headers = [0] * 8 + [case.controls, case.constants, width, rounds] + [0] * 4
    cb = [OUTPUT_BASE // 8, 0, SEED_CONTROLS // 2, SEED_CONSTANTS // 2, 1, WORK_BASE // 8, 0, 0]
    if case.heap_cb:
        prefix_words = 16
        tables[-1] = (1 << 31) | (prefix_words // 4)
        cb = [0] * prefix_words + cb
    blobs = [tables, workspace, headers, constants, controls, output_words, program,
             cb, expected_work, expected_out]
    metadata = dict(metrics, kind=case.kind, groups=case.groups, group_offset=case.group_offset,
                    rounds=rounds, width=width, cached_seed_words=min(len(seed), GROUP_WORDS),
                    packed_seed_words=len(seed) - min(case.group_offset * GROUP_WORDS, len(seed)),
                    heap_cb=case.heap_cb, work_words=len(workspace), output_words=len(output_words),
                    program_words=len(program))
    return user, blobs, metadata


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--rounding", choices=("nearest", "toward-zero"), default="nearest")
    args = parser.parse_args()
    root = args.destination
    root.mkdir(parents=True, exist_ok=True)
    for value in [Fraction(1, 2**25), Fraction(3, 2**25), Fraction(-1, 512),
                  Fraction(2049, 2048), Fraction(2051, 2048), Fraction(65504)]:
        assert to_half(value) == struct.unpack("<H", struct.pack("<e", float(value)))[0]
    all_metadata = {}
    for case in CASES:
        user, blobs, metadata = build_case(case, args.rounding)
        with (root / f"{case.name}.bin").open("wb") as stream:
            stream.write(struct.pack("<10I", MAGIC, case.groups, *user))
            for blob in blobs:
                stream.write(U32.pack(len(blob)))
                stream.write(struct.pack(f"<{len(blob)}I", *blob))
        all_metadata[case.name] = metadata
        print(case.name, json.dumps(metadata, sort_keys=True))
    (root / "cases.json").write_text(json.dumps(all_metadata, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main()
