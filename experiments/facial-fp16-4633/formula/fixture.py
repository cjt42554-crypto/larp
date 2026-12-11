#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Construct valid synthetic formula streams and an exact binary16 snapshot oracle."""

from argparse import ArgumentParser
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


def lane_index(group, stream, lane, lane_word):
    return group * GROUP_WORDS + (stream * WIDTH + lane) * 4 + lane_word


def init(group, stream, state):
    return Operation(
        ADD, lane_index(group, stream, 0, state),
        tuple((lane_index(0, stream, lane, 1), lane_index(0, stream, lane, 3))
              for lane in range(WIDTH)),
    )


def output(group, stream, state):
    return Operation(
        COPY, 0,
        tuple((group * GROUP_SIZE + stream * WIDTH + lane, lane_index(group, stream, lane, state))
              for lane in range(WIDTH)),
    )


def operation(group, stream, slot, snapshot, mixed=False):
    write_bank = 2 * (slot % 2)
    read_bank = write_bank if snapshot else 2 - write_bank
    other = (stream + 5) % STREAMS
    opcode = (ADD, MUL, SUB, MAX, NEG, MIN, ABS)[slot % 7]
    count = WIDTH if not mixed or slot % 3 == 0 else WIDTH - 3 - (stream % 9)
    operands = []
    for lane in range(count):
        x = lane_index(group, other, (lane + 19) % WIDTH, read_bank)
        y = lane_index(0, stream, lane, 3)
        operands.append((x, y) if ARITY[opcode] == 2 else (x,))
    return Operation(opcode, lane_index(group, stream, 0, write_bank), tuple(operands))


def graph(groups, length, snapshot):
    for group in range(groups):
        for stream in range(STREAMS):
            if length == "rounding":
                yield ((init(group, stream, 0), output(group, stream, 0)),)
                continue
            rounds = [[init(group, stream, 0), init(group, stream, 2)]]
            state = 2
            if length == "short":
                for slot in range(1 + stream % 3):
                    rounds[-1].append(operation(group, stream, slot, snapshot))
                    state = 2 * (slot % 2)
            else:
                for r in range(1 + stream % 3):
                    if r:
                        rounds.append([])
                    for slot in range(4 + stream % 4):
                        rounds[-1].append(operation(group, stream, slot, snapshot, mixed=True))
                        state = 2 * (slot % 2)
            rounds[-1].append(output(group, stream, state))
            yield tuple(tuple(r) for r in rounds)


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


def build_case(groups, length, snapshot, rounding="nearest"):
    streams = list(graph(groups, length, snapshot))
    program = encode_program(streams)
    assert list(decode_program(program, len(streams))) == streams
    seeds = []
    for lane in range(GROUP_SIZE):
        seeds.extend((to_half(Fraction(3 + lane % 311, 256)),
                      to_half(Fraction((lane * 17 % 601) - 299, 256)),
                      to_half(Fraction(5 + lane % 253, 256)),
                      to_half(Fraction(144 + (lane * 13 % 128), 256))))
    if length == "rounding":
        # ±(1 + 3/2048) gives 0x3c01/0xbc01 under RTZ and 0x3c02/0xbc02 under RNE.
        seeds[1], seeds[3] = 0x3C00, 0x1600
        seeds[5], seeds[7] = 0xBC00, 0x9600
    controls = [0] * (SEED_CONTROLS * 4) + seeds[:2048]
    constants = [0] * (SEED_CONSTANTS * 4) + seeds[2048:]
    workspace = [0x3555] * (WORK_BASE + groups * GROUP_WORDS + 16)
    output_words = [0xFFFF] * (OUTPUT_BASE + groups * GROUP_SIZE + 8)
    expected_work = workspace.copy()
    expected_out = output_words.copy()
    expected_work[WORK_BASE:WORK_BASE + GROUP_WORDS] = seeds
    shared = [seeds.copy() for _ in range(groups)]
    rounds = max(map(len, streams))
    total_slots = 0
    snapshot_reads = 0
    for group in range(groups):
        work_streams = streams[group * STREAMS:(group + 1) * STREAMS]
        for r in range(rounds):
            present = [s[r] if r < len(s) else () for s in work_streams]
            total_slots += max(map(len, present))
            for slot in range(max(map(len, present))):
                pending, reads = {}, []
                for ops in present:
                    if slot >= len(ops):
                        continue
                    op = ops[slot]
                    for lane, operands in enumerate(op.operands):
                        def read(index):
                            assert 0 <= index < len(workspace) - WORK_BASE
                            reads.append(index)
                            return shared[group][index] if index < GROUP_WORDS else expected_work[WORK_BASE + index]
                        if op.opcode == COPY:
                            first, second = operands
                            assert expected_out[OUTPUT_BASE + first] == 0xFFFF
                            expected_out[OUTPUT_BASE + first] = read(second)
                            continue
                        x, *y = map(read, operands)
                        index = op.destination + lane * 4
                        assert index not in pending
                        assert group * GROUP_WORDS <= index < (group + 1) * GROUP_WORDS
                        pending[index] = calculate(rounding, op.opcode, x, *y)
                snapshot_reads += sum(index in pending for index in reads)
                for index, word in pending.items():
                    expected_work[WORK_BASE + index] = word
                    if index < GROUP_WORDS:
                        shared[group][index] = word
    assert (snapshot_reads > 0) == snapshot
    assert 0xFFFF not in expected_out[OUTPUT_BASE:OUTPUT_BASE + groups * GROUP_SIZE]
    user = [0, 0, 0, 0, 3 << 5, 0, 0, 0]
    tables = [0] * 3 + list(range(1, 9))
    headers = [0] * 8 + [2048, 2048, WIDTH, rounds] + [0] * 4
    cb = [1, 0, SEED_CONTROLS // 2, SEED_CONSTANTS // 2, 1, WORK_BASE // 8, 0, 0]
    blobs = [tables, workspace, headers, constants, controls, output_words, program,
             cb, expected_work, expected_out]
    metadata = dict(groups=groups, rounds=rounds, serialized_slots=total_slots,
                    simultaneous_read_write=snapshot_reads, work_words=len(workspace),
                    output_words=len(output_words), program_words=len(program))
    return user, blobs, metadata


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--rounding", choices=("nearest", "toward-zero"), default="nearest")
    args = parser.parse_args()
    root = args.destination
    root.mkdir(parents=True, exist_ok=True)
    for v in [Fraction(1, 2**25), Fraction(3, 2**25), Fraction(-1, 512),
              Fraction(2049, 2048), Fraction(2051, 2048), Fraction(65504)]:
        assert to_half(v) == struct.unpack("<H", struct.pack("<e", float(v)))[0]
    cases = [("rounding", 1), ("snapshot", 1), ("snapshot", 4),
             ("short", 1), ("short", 8), ("long", 1), ("long", 8)]
    metadata = {}
    for variant, groups in cases:
        case = f"{variant}-g{groups}"
        user, blobs, info = build_case(groups, variant, variant == "snapshot", args.rounding)
        with (root / f"{case}.bin").open("wb") as stream:
            stream.write(struct.pack("<10I", MAGIC, groups, *user))
            for blob in blobs:
                stream.write(U32.pack(len(blob)))
                stream.write(struct.pack(f"<{len(blob)}I", *blob))
        metadata[case] = info
        print(case, json.dumps(info, sort_keys=True))
    (root / "cases.json").write_text(json.dumps(metadata, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main()
