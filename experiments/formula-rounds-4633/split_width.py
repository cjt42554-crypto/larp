#!/usr/bin/env python3
"""Generate a nonzero-group formula fixture or check its complete readback."""

from argparse import ArgumentParser
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parent
STEM = "split-width-g1"
GROUP_SIZE = 1024
GROUP_BASE = 1024
WIDTH = 17
ROUNDS = 4
FIRST_STREAM, FIRST_LANE = divmod(GROUP_BASE, WIDTH)
LAST_STREAM, LAST_LANE = divmod(GROUP_BASE + GROUP_SIZE - 1, WIDTH)
CACHE_WORDS = 4096
AFTER_EMPTY_WORK = 4432
AFTER_EMPTY_OUTPUT = GROUP_BASE + 256
WORK_SENTINEL = 0x3555
OUTPUT_SENTINEL = 0xFFFF


@dataclass(frozen=True)
class Sequence:
    stream: int
    scratch: int
    lanes: int
    negations: int


FIRST = Sequence(FIRST_STREAM, 256, WIDTH, 6)
OTHER = Sequence(FIRST_STREAM + 1, 512, 5, 2)
LAST = Sequence(LAST_STREAM, 4160, WIDTH, 1)


def thread_streams(base, width):
    return tuple(divmod(base + thread, width) for thread in range(GROUP_SIZE))


def represented_streams(base, width):
    return tuple(stream for thread, (stream, lane) in enumerate(thread_streams(base, width))
                 if thread == 0 or lane == 0)


def check_representatives():
    widths = (1, 2, 3, 7, 16, WIDTH, 31, 32, 63, 64, 65, 1023, 1024, 1025, 2048, 65535, 2**32 - 1)
    for width in widths:
        for base in (0, GROUP_BASE, 2 * GROUP_BASE, 63 * GROUP_SIZE, 2**32 - GROUP_SIZE):
            expected = tuple(range(base // width, (base + GROUP_SIZE - 1) // width + 1))
            assert represented_streams(base, width) == expected, (base, width)


def open_rounds(decoded, round_no):
    return tuple(stream[round_no] if round_no < len(stream) else () for stream in decoded)


def limits(decoded, groups):
    streams = tuple(groups)
    return tuple(max((len(ops[stream]) for stream in streams), default=0)
                 for ops in (open_rounds(decoded, round_no) for round_no in range(ROUNDS)))


def schedule(decoded, round_limit):
    from fixture import COPY, NEG

    threads = thread_streams(GROUP_BASE, WIDTH)
    for round_no, bound in enumerate(round_limit):
        by_slot = [[] for _ in range(bound)]
        readers, writers, outputs = defaultdict(set), defaultdict(set), set()
        rounds = open_rounds(decoded, round_no)
        for thread, (stream, lane) in enumerate(threads):
            for slot, op in enumerate(rounds[stream][:bound]):
                if lane >= len(op.operands):
                    continue
                if op.opcode == COPY:
                    target, source = op.operands[lane]
                    assert target not in outputs
                    outputs.add(target)
                else:
                    assert op.opcode == NEG
                    source, = op.operands[lane]
                    target = op.destination + 4 * lane
                    writers[target].add(thread)
                readers[source].add(thread)
                by_slot[slot].append((op.opcode, target, source))
        assert all(len(owners | readers[index]) == 1 for index, owners in writers.items())
        yield by_slot


def simulate(decoded, round_limit, seed, workspace, outputs):
    from fixture import COPY, WORK_BASE, OUTPUT_BASE

    expected_work, expected_out = workspace.copy(), outputs.copy()
    cache = dict(enumerate(seed))

    def read(index):
        assert 0 <= index < len(workspace) - WORK_BASE - 16
        return cache.get(index, expected_work[WORK_BASE + index])

    for slots in schedule(decoded, round_limit):
        for actions in slots:
            values = [(opcode, dest, read(src)) for opcode, dest, src in actions]
            for opcode, destination, value in values:
                if opcode == COPY:
                    assert 0 <= destination < len(outputs) - OUTPUT_BASE - 8
                    expected_out[OUTPUT_BASE + destination] = value
                    continue
                assert 0 <= destination < len(workspace) - WORK_BASE - 16
                word = value ^ 0x8000
                expected_work[WORK_BASE + destination] = word
                if destination < CACHE_WORDS:
                    cache[destination] = word
    return expected_work, expected_out


def op_sequence(layout, seeds):
    from fixture import COPY, NEG, Operation

    seed_sources = tuple(((layout.stream + lane) % len(seeds),) for lane in range(layout.lanes))
    scratch_sources = tuple((layout.scratch + 4 * lane,) for lane in range(layout.lanes))
    output_pairs = tuple((layout.stream * WIDTH + lane, address)
                         for lane, (address,) in enumerate(scratch_sources))
    ops = (Operation(NEG, layout.scratch, seed_sources),)
    ops += (Operation(NEG, layout.scratch, scratch_sources),) * (layout.negations - 1)
    return (*ops, Operation(COPY, 0, output_pairs))


def oracle(seed, workspace, outputs):
    from fixture import OUTPUT_BASE, WORK_BASE

    expected_work, expected_out = workspace.copy(), outputs.copy()
    for layout in (FIRST, OTHER, LAST):
        for lane in range(layout.lanes):
            global_thread = layout.stream * WIDTH + lane
            if GROUP_BASE <= global_thread < GROUP_BASE + GROUP_SIZE:
                value = seed[(layout.stream + lane) % len(seed)] ^ (0x8000 if layout.negations % 2 else 0)
                expected_work[WORK_BASE + layout.scratch + 4 * lane] = value
                expected_out[OUTPUT_BASE + global_thread] = value
    for lane in range(WIDTH - FIRST_LANE):
        source = FIRST.scratch + 4 * (WIDTH - 1 - lane)
        value = expected_work[WORK_BASE + source] ^ 0x8000
        expected_work[WORK_BASE + AFTER_EMPTY_WORK + 4 * lane] = value
        expected_out[OUTPUT_BASE + AFTER_EMPTY_OUTPUT + lane] = value
    return expected_work, expected_out


def generated():
    from fixture import COPY, MAGIC, NEG, Operation, OUTPUT_BASE, WORK_BASE, decode_program, encode_program

    check_representatives()
    assert (FIRST_STREAM, FIRST_LANE, LAST_STREAM, LAST_LANE) == (60, 4, 120, 7)
    seed = [0x3C00 + 23 * lane for lane in range(16)]
    workspace = [WORK_SENTINEL] * (WORK_BASE + 4608 + 16)
    outputs = [OUTPUT_SENTINEL] * (OUTPUT_BASE + GROUP_BASE + GROUP_SIZE + 8)
    expected_work, expected_out = oracle(seed, workspace, outputs)

    streams = [() for _ in range(LAST_STREAM + 1)]
    streams[FIRST.stream] = (op_sequence(FIRST, seed),)
    streams[LAST.stream] = (op_sequence(LAST, seed), ())
    copy_inputs = tuple((FIRST.scratch + 4 * lane,) for lane in reversed(range(FIRST_LANE, WIDTH)))
    copies = tuple((AFTER_EMPTY_OUTPUT + lane, AFTER_EMPTY_WORK + 4 * lane) for lane in range(len(copy_inputs)))
    after_empty = (Operation(NEG, AFTER_EMPTY_WORK, copy_inputs), Operation(COPY, 0, copies))
    streams[OTHER.stream] = (op_sequence(OTHER, seed), (), after_empty)
    program = encode_program(streams)
    decoded = list(decode_program(program, len(streams)))
    assert decoded == streams

    threads = thread_streams(GROUP_BASE, WIDTH)
    all_threads = limits(decoded, (stream for stream, _ in threads))
    representatives = limits(decoded, represented_streams(GROUP_BASE, WIDTH))
    mutant = limits(decoded, tuple(stream for stream, lane in threads if lane == 0))
    assert all_threads == representatives == (7, 0, 2, 0)
    assert mutant == (3, 0, 2, 0)
    assert (expected_work, expected_out) == simulate(decoded, representatives, seed, workspace, outputs)
    wrong_work, wrong_out = simulate(decoded, mutant, seed, workspace, outputs)
    output_index = OUTPUT_BASE + GROUP_BASE
    work_index = WORK_BASE + FIRST.scratch + 4 * FIRST_LANE
    assert (expected_out[output_index], wrong_out[output_index]) == (0x3C00, 0xFFFF)
    assert (expected_work[work_index], wrong_work[work_index]) == (0x3C00, 0xBC00)
    work_errors = sum(a != b for a, b in zip(expected_work, wrong_work))
    output_errors = sum(a != b for a, b in zip(expected_out, wrong_out))
    final_round_writes = WIDTH - FIRST_LANE
    assert work_errors == output_errors == (WIDTH - FIRST_LANE) + final_round_writes

    user = [0, 0, 0, 0, 3 << 5, GROUP_BASE // GROUP_SIZE, 0, 0]
    tables = [0] * 3 + list(range(1, 9))
    headers = [0] * 8 + [5, 7, WIDTH, ROUNDS] + [0] * 4
    controls = [0x7777] * 8 + seed[:8]
    constants = [0x6666] * 16 + seed[8:]
    cb = [OUTPUT_BASE // 8, 0, 1, 2, 1, WORK_BASE // 8, 0, 0]
    buffers = [tables, workspace, headers, constants, controls, outputs, program, cb, expected_work, expected_out]
    header = struct.pack("<10I", MAGIC, 1, *user)
    report = (f"CPU maximum by round {all_threads}. Omitting thread 0 gives {mutant}.\n"
              f"Output word {output_index} should be 0x{expected_out[output_index]:04x}"
              f" and becomes 0x{wrong_out[output_index]:04x} in the mutant.\n"
              f"Workspace word {work_index} should be 0x{expected_work[work_index]:04x}"
              f" and becomes 0x{wrong_work[work_index]:04x} in the mutant.\n"
              f"The mutant differs in {work_errors} workspace words and {output_errors} output words.")
    return header, buffers, report


def verify_capture(directory, buffers, replicas):
    work, output = buffers[-2:]
    codec = struct.Struct(f"<{len(work) + len(output)}I")
    expected = (*work, *output)
    for arm in ("mainline", "pr"):
        path = directory / f"{STEM}-{arm}.bin"
        actual = path.read_bytes()
        if len(actual) != replicas * codec.size:
            raise SystemExit(f"{arm} has {len(actual)} readback bytes, expected {replicas * codec.size}")
        for replay, words in enumerate(codec.iter_unpack(actual)):
            for index, (wanted, received) in enumerate(zip(expected, words)):
                if wanted != received:
                    buffer = "workspace" if index < len(work) else "output"
                    local = index if index < len(work) else index - len(work)
                    raise SystemExit(f"{arm} repeat {replay} {buffer} word {local} "
                                     f"expected 0x{wanted:04x}, read 0x{received:04x}")
    print(f"Verified {2 * replicas} dispatch readbacks containing {2 * replicas * len(expected)} words.")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, default=ROOT.parent / "formula-mainline/public",
                        help="source directory containing the existing formula fixture.py")
    actions = parser.add_subparsers(dest="action", required=True)
    writer = actions.add_parser("generate")
    writer.add_argument("destination", type=Path, nargs="?", default=ROOT, help="output directory")
    checker = actions.add_parser("verify")
    checker.add_argument("capture", type=Path, help="runner output directory")
    checker.add_argument("--replicas", type=int, default=3)
    actions.add_parser("self-test")
    args = parser.parse_args()
    sys.dont_write_bytecode = True
    sys.path.append(str(args.replay.resolve()))
    header, buffers, report = generated()
    if args.action == "generate":
        args.destination.mkdir(parents=True, exist_ok=True)
        path = args.destination / f"{STEM}.bin"
        with path.open("wb") as stream:
            stream.write(header)
            for words in buffers:
                stream.write(struct.pack(f"<{len(words) + 1}I", len(words), *words))
        print(path)
    elif args.action == "verify":
        if args.replicas < 1:
            parser.error("--replicas must be positive")
        verify_capture(args.capture, buffers, args.replicas)
        return
    print(report)


if __name__ == "__main__":
    main()
