#!/usr/bin/env python3
"""Generate a mixed-count formula fixture and check its full GPU readback."""

from argparse import ArgumentParser
from pathlib import Path
import struct
import sys

WIDTH = 17
ROUNDS = 5
GROUP = 1024


def generated():
    from fixture import COPY, MAGIC, NEG, Operation, WORK_BASE, OUTPUT_BASE, encode_program, decode_program

    streams = [() for _ in range((GROUP + WIDTH - 1) // WIDTH)]
    seed = [0x3C00 + 23 * i for i in range(16)]
    workspace = [0x3555] * (WORK_BASE + 4400)
    outputs = [0xFFFF] * (OUTPUT_BASE + GROUP + 8)
    expected_work, expected_out = workspace.copy(), outputs.copy()
    expected_work[WORK_BASE:WORK_BASE + len(seed)] = seed
    for stream, count, negations in ((2, WIDTH, 7), (7, 5, 3), (60, 4, 1)):
        base = stream * WIDTH
        start = 256 + 4 * base
        inputs = tuple(((stream + lane) % len(seed),) for lane in range(count))
        same_lane = tuple((start + 4 * lane,) for lane in range(count))
        copy_out = tuple((base + lane, start + 4 * lane) for lane in range(count))
        operations = [Operation(NEG, start, inputs)]
        operations.extend(Operation(NEG, start, same_lane) for _ in range(negations - 1))
        operations.append(Operation(COPY, 0, copy_out))
        streams[stream] = ((), tuple(operations))
        for lane, (source,) in enumerate(inputs):
            word = seed[source] ^ (0x8000 if negations % 2 else 0)
            expected_work[WORK_BASE + start + 4 * lane] = word
            expected_out[OUTPUT_BASE + base + lane] = word

    copy_later = tuple((3 * WIDTH + lane, 256 + 4 * (2 * WIDTH + WIDTH - 1 - lane)) for lane in range(WIDTH))
    streams[3] = ((), (), (), (Operation(COPY, 0, copy_later),))
    for target, source in copy_later:
        expected_out[OUTPUT_BASE + target] = expected_work[WORK_BASE + source]

    program = encode_program(streams)
    assert list(decode_program(program, len(streams))) == streams
    limits = [[len(s[r]) if r < len(s) else 0 for s in streams] for r in range(ROUNDS)]
    assert list(map(max, limits)) == [0, 8, 0, 1, 0]
    for wave in (32, 64):
        # With consecutive physical lanes, reducing only wave leaders would miss the longest stream.
        assert max(limits[1][i // WIDTH] for i in range(0, GROUP, wave)) == 4
    user = [0, 0, 0, 0, 3 << 5, 0, 0, 0]
    tables = [0] * 3 + list(range(1, 9))
    headers = [0] * 8 + [5, 7, WIDTH, ROUNDS] + [0] * 4
    constants = [0x6666] * 16 + seed[8:]
    controls = [0x7777] * 8 + seed[:8]
    cb = [1, 0, 1, 2, 1, WORK_BASE // 8, 0, 0]
    buffers = [tables, workspace, headers, constants, controls, outputs, program, cb, expected_work, expected_out]
    return struct.pack("<10I", MAGIC, 1, *user), buffers


def make_fixture(destination):
    header, buffers = generated()
    with destination.open("wb") as stream:
        stream.write(header)
        for words in buffers:
            stream.write(struct.pack(f"<{len(words)+1}I", len(words), *words))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="mixed-width capture directory")
    parser.add_argument("--replay", type=Path, default=Path(__file__).resolve().parent.parent / "formula-mainline")
    args = parser.parse_args()
    sys.dont_write_bytecode = True
    sys.path.append(str(args.replay.resolve()))
    _, buffers = generated()
    expected = [*buffers[-2], *buffers[-1]]
    encoded = struct.pack(f"<{len(expected)}I", *expected)
    for arm in ("mainline", "pr"):
        actual = (args.capture / f"mixed-width-g1-{arm}.bin").read_bytes()
        assert actual == encoded * 3, (arm, "mixed-width readback differs")
    print(f"Mixed stream widths and counts matched across six dispatches and {6*len(expected)} readback words.")
