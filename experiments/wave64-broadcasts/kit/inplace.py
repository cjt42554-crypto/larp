#!/usr/bin/env python3
"""Small correctness-only probe. The output replaces its own input in the same dispatch."""

from pathlib import Path
import struct, sys, csv
from hashlib import sha256
from fixtures import SEEDS, assemble, W
from workloads import value, THREADS

NAMES = ("half", "reverse", "self", "cycle", "rotating", "alternating")
DEPTHS = (4, 8, 31, 64)


def mask(kind, i):
    return {
        "half": 32,
        "reverse": 63,
        "self": 0,
        "cycle": (11 * i + 1) % 64,
        "rotating": 1 << (i % 6),
        "alternating": 32 + (i % 2) * 31,
    }[kind]


def source(kind, n):
    code = [
        "s_mov_b32 s5, 0",
        "s_load_dwordx4 s[16:19], s[4:5], 0",
        "s_waitcnt lgkmcnt(0)",
        "v_mov_b32 v24, v0",
        "v_mov_b32 v27, s8",
        "v_lshlrev_b32 v27, 7, v27",
        "v_add_nc_u32 v27, v24, v27",
        "v_lshlrev_b32 v27, 2, v27",
        "v_xor_b32 v6, s0, v24",
    ]
    for i in range(n):
        code += [
            f"v_xor_b32 v29, {4 * mask(kind, i)}, v27",
            "buffer_load_dword v10, v29, s[16:19], 0 offen",
            "s_waitcnt vmcnt(0)",
            "v_add_nc_u32 v3, v10, v6",
            "v_readfirstlane_b32 s12, v3",
            "v_mov_b32 v7, s12",
            "v_lshlrev_b32 v7, 1, v7",
            "v_add_nc_u32 v6, v7, v6",
        ]
    return tuple(
        code + ["v_mov_b32 v3, v6", "buffer_store_dword v3, v27, s[16:19], 0 offen", "s_endpgm"]
    )


def oracle(kind, n, root):
    initial = [value(i) for i in range(THREADS)]
    state = [root[0] ^ j for j in range(THREADS)]
    for i in range(n):
        # Prior reads all refer to the image before the terminal store.
        src = [(initial[j ^ mask(kind, i)] + x) & W for j, x in enumerate(state)]
        state = [(x + 2 * src[j - j % 64]) & W for j, x in enumerate(state)]
    assert all(x != y for x, y in zip(state, initial, strict=True))
    return state


def fixtures(folder):
    base = Path(folder)
    root = base / "guest"
    root.mkdir(parents=True)
    with (root / "sources.tsv").open("x") as f:
        out = csv.writer(f, delimiter="\t", lineterminator="\n")
        out.writerow(("program", "source", "code", "oracle", "bytes"))
        for kind in NAMES:
            for n in DEPTHS:
                name = f"{kind}-{n}"
                code = source(kind, n)
                src = "\n".join(code) + "\n"
                data = b"".join(struct.pack("<I", v) for v in assemble(64, code))
                expected = b"".join(
                    struct.pack("<132I", *seed, *oracle(kind, n, seed)) for seed in SEEDS
                )
                (root / (name + ".s")).write_text(src)
                (root / (name + ".gcn")).write_bytes(data)
                (root / (name + ".oracle")).write_bytes(expected)
                out.writerow(
                    [
                        name,
                        *[sha256(x).hexdigest() for x in (src.encode(), data, expected)],
                        len(data),
                    ]
                )
    text = Path(__file__).with_name("clock.rs").read_text()

    def change(a, b):
        nonlocal text
        assert text.count(a) == 1, a
        text = text.replace(a, b)

    change(
        '["pure", "opaque", "memory", "mixed", "holes", "control"]',
        str(list(NAMES)).replace("'", '"'),
    )
    change("[1, 8, 32, 64]", str(list(DEPTHS)))
    change(
        "let samples = first.map(|first| {",
        'assert!(first.is_none(), "verification only");\n        let samples = first.map(|first| {',
    )
    change("groups: 8,", "groups: 2048,")
    change(
        "for (pipeline, back) in pipelines.iter().zip(&readback) {",
        "for (pipeline, back) in pipelines.iter().zip(&readback) {\n            // Restore the input before each independent dispatch.",
    )
    change(
        "            list.CopyBufferRegion(&output, 0, &sentinel, 0, bytes);",
        "            list.CopyBufferRegion(&output, 0, &inputs, 0, bytes);",
    )
    (base / "inplace.rs").write_text(text)


if __name__ == "__main__":
    fixtures(sys.argv[1])
